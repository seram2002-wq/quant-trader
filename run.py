"""매매 실행기: 여러 전략을 동시에 돌린다

    python run.py           장중 실행 (09:05~15:15, 15:20 종료)
    python run.py --check   지금 시점의 전략별 판단만 출력 (주문, 가상 매매 모두 안 함)

전략 목록과 계좌(모의투자/가상) 설정은 config.py의 STRATEGIES에 있다.
전략마다 장부, 슬랙 채널, 메시지 앞머리가 따로다.
"""
import csv
import os
import sys
import threading
import time
import socket
import importlib
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / '.env', override=True)        # 이 폴더의 .env만 읽는다

import config                                     # noqa: E402
from trader.kis_client import KISClient, KISError  # noqa: E402
from trader.paper_broker import PaperBroker      # noqa: E402
from trader.mock_broker import MockBroker        # noqa: E402
from trader.notifier import Notifier             # noqa: E402
from trader import market                        # noqa: E402
from trader.live_board import LiveBoard          # noqa: E402

LOCK_PORT = 47285       # 중복 실행 방지용
ACCOUNT_LABEL = {'mock': '모의', 'paper': '가상'}
UNIVERSE_CACHE = {}     # 같은 전략(모의투자, 그림자, 다른 버전)은 감시 종목 목록을 같이 쓴다 {universe_key: (시각, 목록, 설명)}


def hhmm(t):
    return t.hour * 100 + t.minute


def fmt(t):
    return f'{t // 100}:{t % 100:02d}'


class Quotes:
    """현재가 조회. 같은 종목은 QUOTE_TTL초 안에 다시 조회하지 않고 여러 전략이 같이 쓴다."""

    def __init__(self, client):
        self.client = client
        self.cache = {}

    def get(self, code):
        hit = self.cache.get(code)
        if hit and time.time() - hit[0] < config.QUOTE_TTL:
            return hit[1]
        quote = self.client.get_price(code)
        self.cache[code] = (time.time(), quote)
        return quote


class Runner:
    """전략 하나를 돌리는 단위 (전략 + 장부 + 알림)"""

    def __init__(self, spec, client, quotes):
        module_name, class_name = spec['strategy'].rsplit('.', 1)
        self.strategy = getattr(importlib.import_module('strategies.' + module_name), class_name)()
        self.spec = spec
        self.client, self.quotes = client, quotes
        account = spec['account']
        label = f'{ACCOUNT_LABEL[account]}·{self.strategy.name} {self.strategy.VERSION}'
        self.note = Notifier(spec['channel'], label)
        self.strategy.log = self.note.log               # 전략 안의 진행 상황도 같은 로그에
        self.strategy.notify = self.note.send           # 전략이 슬랙에 직접 알릴 때 (예: 악재 공시로 제외)
        book = spec.get('book') or f'{account}_{module_name}'   # 같은 파일의 두 버전을 동시에 돌릴 때 'book'으로 구분
        self.strategy.book = book                       # 판단 기록을 장부 폴더에 남기는 전략용 (v3)
        if account == 'mock':
            self.broker = MockBroker(book, spec['capital'], self.strategy.VERSION, client, self.note)
        else:
            self.broker = PaperBroker(book, spec['capital'], self.strategy.VERSION, spec.get('slippage'))
        self.infos, self.no_data = {}, set()
        self.symbols, self.universe_time = {}, 0.0
        self.prices = {}
        self.budget = 0
        self.reported_hour = None
        self.reported_equity = None  # 마지막으로 슬랙에 보낸 총자산 (report_move 비교용)
        self.done = False
        self.last_error = ''
        self.picks = []

    # ------------------------------------------------------------ 준비
    def start(self):
        self.broker.start_day(datetime.now().strftime('%Y%m%d'))
        equity = self.broker.equity({})
        self.budget = int(self.spec['capital'] * self.spec['budget'])
        s = self.strategy
        start, end = (market.at(x) for x in s.buy_window)
        if s.morning_exit is not None:
            plan = f'매수 {fmt(start)}~{fmt(end)}, 다음 날 {fmt(market.at(s.morning_exit))} 매도'
        elif s.rebalance_time is not None:
            plan = f'{fmt(market.at(s.rebalance_time))} 종목 교체'
        else:
            plan = f'매수 판단 {fmt(start)}~{fmt(end)}'
        if s.morning_exit is None:
            plan += ', 다음 날까지 보유' if s.hold_overnight else f', {fmt(market.at(config.EXIT_TIME))} 일괄 매도'
        open_, close = market.hours()
        if (open_, close) != config.MARKET_HOURS:
            plan += f' (오늘 장 시간 {fmt(open_)}~{fmt(close)})'
        self.note.log('슬랙 알림 : ' + self.note.status())
        self.say(f'시작 : {plan}\n'
                       f'자금 {self.spec["capital"]:,}원 (현재 {equity:,.0f}원), '
                       f'종목당 {self.budget:,}원, 최대 {self.spec["max_positions"]}종목, '
                       f'보유 {len(self.broker.positions)}종목')

    def refresh_universe(self):
        if self.symbols and time.time() - self.universe_time < config.UNIVERSE_REFRESH:
            return
        self.universe_time = time.time()
        key = self.strategy.universe_key or type(self.strategy).__name__
        cached = UNIVERSE_CACHE.get(key)
        if cached and time.time() - cached[0] < config.UNIVERSE_REFRESH:
            symbols, source = cached[1], cached[2]
        else:
            try:
                symbols, source = self.strategy.universe(self.client)
                UNIVERSE_CACHE[key] = (time.time(), symbols, source)
            except Exception as ex:
                if self.symbols:
                    self.note.log(f'감시 종목 갱신 실패, 이전 목록 유지 ({ex})')
                    return
                raise
        if symbols and symbols != self.symbols:
            self.symbols = symbols
            names = [n for n, _ in symbols.values()]
            self.note.log(f'감시 종목 {len(names)}개 ({source}) : '
                          + ', '.join(names[:10]) + (' ...' if len(names) > 10 else ''))

    def info(self, code, name):
        if code not in self.infos:
            info = self.strategy.prepare(self.client, code, datetime.now().strftime('%Y%m%d'))
            if info is None:
                if code not in self.no_data:
                    self.no_data.add(code)
                    self.note.log(f'{name}({code}) : 오늘 시세가 아직 없습니다.')
                return None
            self.infos[code] = info
            desc = self.strategy.describe(info)
            if desc:
                self.note.log(f'{name}({code}) : {desc}')
        return self.infos[code]

    # ------------------------------------------------------------ 한 바퀴
    def buying(self, now):
        """매수 창 안인지. 종목 교체 전략(급등주)은 buy_window를 안 써서 제외: 첫 판단 조회가 길어 맨 뒤에 돌아야 함 (config order 2)"""
        if self.strategy.rebalance_time is not None:
            return False
        start, end = (market.at(x) for x in self.strategy.buy_window)
        return start <= hhmm(now) < end

    def step(self, now):
        t, s = hhmm(now), self.strategy
        start, end = (market.at(x) for x in s.buy_window)
        if s.morning_exit is not None and t >= market.at(s.morning_exit):
            self.morning_sell(now)
        if t >= market.at(config.EXIT_TIME if s.exit_time is None else s.exit_time):
            self.close_day()
            return
        if t < market.at(config.START_TIME):
            return
        in_window = start <= t < end

        # 보유 종목: 장중 매도 조건이 있는 전략만 계속 확인
        if self.strategy.intraday_exit:
            for code in list(self.broker.positions):
                p = self.broker.positions[code]
                info = self.info(code, p.get('name', code)) or {}
                quote = self.quotes.get(code)
                self.prices[code] = quote['price']
                self.broker.update_high(code, quote['price'])
                reason = self.strategy.should_sell(info, p, quote)
                if reason:
                    self.sell(code, quote['price'], reason)

        # 종목 교체 전략: 하루 한 번 정해진 시각에
        if s.rebalance_time is not None:
            if (market.at(s.rebalance_time) <= t < market.at(config.EXIT_TIME)
                    and not self.broker.flag_today('rebalanced')):
                self.rebalance()

        # 매수 판단
        slots = self.spec['max_positions'] - len(self.broker.positions)
        if in_window and slots > 0 and s.rebalance_time is None:
            self.refresh_universe()
            candidates = []
            for code, (name, kind) in self.symbols.items():
                if code in self.broker.positions:
                    continue
                if not self.strategy.allow_reentry and self.broker.traded_today(code):
                    continue
                info = self.info(code, name)
                if info is None:
                    continue
                quote = self.quotes.get(code)
                self.prices[code] = quote['price']
                reason = self.strategy.should_buy(info, quote)
                if reason:
                    candidates.append((code, info, quote, reason))
            ranked = self.strategy.pick(candidates)
            self.picks = [c[0] for c in ranked]     # NewsCheck가 읽는 매수 후보 순서 (매매에는 쓰지 않음)
            for code, info, quote, reason in ranked[:slots]:
                name, kind = self.symbols[code]
                qty = self.broker.buy(code, name, kind, quote['price'], self.budget, reason)
                if qty:
                    p = self.broker.positions[code]
                    self.note.send(f'매수 : {name}({code}) {qty:,}주, 체결가 {p["avg_price"]:,.0f}원 - {reason}')

        # 매시 잔고 알림
        if (self.broker.positions and now.minute >= config.REPORT_MINUTE
                and self.reported_hour != now.hour):
            self.reported_hour = now.hour
            for code in self.broker.positions:
                self.prices[code] = self.quotes.get(code)['price']
            self.report_hourly()

    def say(self, message):
        """조용한 전략(quiet)은 로그에만, 아니면 슬랙까지"""
        (self.note.log if self.strategy.quiet else self.note.send)(message)

    def report_hourly(self):
        move = self.strategy.report_move
        eq = self.broker.equity(self.prices)
        if self.reported_equity is None:
            self.reported_equity = self.broker.state['today'].get('start_equity', eq)
        if move is not None and abs(eq - self.reported_equity) >= move * self.spec['capital']:
            self.reported_equity = eq
            self.note.send(self.broker.summary(self.prices))
        else:
            self.note.log(self.broker.summary(self.prices))

    def sell(self, code, price, reason):
        name = self.broker.positions[code].get('name', code)
        profit, p = self.broker.sell(code, price, reason)
        rate = profit / p['cost'] * 100 if p['cost'] else 0
        self.note.send(f'매도 : {name}({code}) {p["qty"]:,}주, 매입가 {p["avg_price"]:,.0f} '
                       f'→ 약 {price:,}원, 손익 {profit:+,}원 ({rate:+.2f}%) - {reason}')

    def morning_sell(self, now):
        """전날(또는 그 전에) 산 종목을 판다. 오늘 산 종목은 그대로 둔다"""
        # 개장 직후 몇 초는 거래량이 있어도 현재가·시가가 전날 값일 때가 있음 (11~12월 14번 중 7번) → 1분 뒤부터 판단
        if hhmm(now) < market.at(1):
            return
        today = now.strftime('%Y-%m-%d')
        default = f'다음 날 {fmt(market.at(self.strategy.morning_exit))} 매도'
        for code in list(self.broker.positions):
            p = self.broker.positions[code]
            if p.get('time', '')[:10] < today:
                quote = self.quotes.get(code)
                if not quote.get('volume'):
                    continue
                self.prices[code] = quote['price']
                reason = self.strategy.morning_reason(self.client, quote, hhmm(now), default)
                if reason:
                    # '시가 매도'는 오늘 시가로 기록 (장 전 시장가 주문이면 시가에 체결). 모의계좌는 어차피 시장가 주문
                    at_open = reason.startswith(default) and quote.get('open')
                    self.sell(code, quote['open'] if at_open else quote['price'], reason)

    def rebalance(self):
        """목표 종목에 없는 보유 종목은 팔고, 새 종목은 산다. 오늘 한 번만"""
        targets, report = self.strategy.targets(self.client, dict(self.broker.positions),
                                                self.spec['max_positions'])
        keep = {x['code'] for x in targets}
        for code in list(self.broker.positions):
            if code not in keep:
                quote = self.quotes.get(code)
                self.prices[code] = quote['price']
                self.sell(code, quote['price'], '순위 밖으로 밀림')
        for x in targets:
            if x['code'] in self.broker.positions:
                continue
            if len(self.broker.positions) >= self.spec['max_positions']:
                break
            quote = self.quotes.get(x['code'])
            self.prices[x['code']] = quote['price']
            qty = self.broker.buy(x['code'], x['name'], x['kind'], quote['price'], self.budget, x['reason'])
            if qty:
                p = self.broker.positions[x['code']]
                self.note.send(f'매수 : {x["name"]}({x["code"]}) {qty:,}주, '
                               f'체결가 {p["avg_price"]:,.0f}원 - {x["reason"]}')
        self.broker.set_flag_today('rebalanced')
        self.say(report)

    def close_day(self):
        """일괄 매도. 다 팔리면 정리 알림 후 done (다음 날까지 보유하는 전략은 팔지 않음)"""
        if self.strategy.hold_overnight:
            if not self.done:
                self.done = True
                for code in self.broker.positions:
                    self.prices[code] = self.quotes.get(code)['price']
                self.say('장 마감 정리 (다음 날까지 보유)\n' + self.broker.summary(self.prices))
            return
        for code in list(self.broker.positions):
            quote = self.quotes.get(code)
            self.prices[code] = quote['price']
            self.sell(code, quote['price'], f'{fmt(market.at(config.EXIT_TIME))} 일괄 매도')
        if not self.broker.positions and not self.done:
            self.done = True
            self.say('장 마감 정리\n' + self.broker.summary(self.prices))

    def check(self):
        """지금 시점의 판단만 출력"""
        print(f'\n== {self.note.prefix.strip()} ({self.spec["account"]}) ==')
        if self.strategy.rebalance_time is not None:
            targets, report = self.strategy.targets(self.client, dict(self.broker.positions),
                                                    self.spec['max_positions'])
            print(report)
            print('들고 갈 종목 : ' + (', '.join(x['name'] for x in targets) or '없음'))
            return
        self.refresh_universe()
        for code, (name, kind) in self.symbols.items():
            info = self.info(code, name)
            if info is None:
                print(f'{name}({code}) : 오늘 시세 없음')
                continue
            quote = self.quotes.get(code)
            reason = self.strategy.should_buy(info, quote)
            extra = f', VWAP {quote["vwap"]:,.0f}' if quote.get('vwap') else ''
            print(f'{name}({code}) : 현재가 {quote["price"]:,}, 시가 {quote["open"]:,}{extra}'
                  f'  →  {"매수 신호: " + reason if reason else "대기"}')


def main():
    client = KISClient()
    quotes = Quotes(client)
    # 가상 장부를 먼저 돌린다: 가상은 바로 체결되고, 모의투자는 주문·체결 확인에 시간이 걸려서
    # 그림자 장부가 모의투자와 같은 시점의 시세로 판단하게 하려는 것
    # 'order': 1인 전략은 모의투자 뒤에 (종목이 많은 실험 장부가 모의투자 판단을 늦추지 않게)
    specs = sorted(config.STRATEGIES, key=lambda s: (s.get('order', 0), s['account'] != 'paper'))
    runners = [Runner(spec, client, quotes) for spec in specs]
    mocks = [r.broker for r in runners if isinstance(r.broker, MockBroker)]
    for b in mocks:                                  # 한 모의 계좌를 나눠 쓰는 장부끼리 서로의 종목을 안다
        b.peers = [x for x in mocks if x is not b]

    if '--check' in sys.argv:
        for r in runners:
            try:
                r.check()
            except KISError as ex:
                print('실패 :', ex)
        return

    if datetime.now().strftime('%Y%m%d') in config.HOLIDAYS:
        print('오늘은 휴장일입니다 (config.HOLIDAYS). 실행하지 않습니다.')
        return

    lock = socket.socket()                          # 같은 프로그램이 두 개 돌지 않게
    try:
        lock.bind(('127.0.0.1', LOCK_PORT))
    except OSError:
        print('이미 실행 중입니다. 이 창은 종료합니다.')
        return

    for r in runners:
        for attempt in range(1, 6):                 # 시작 준비 실패 시 30초 간격으로 재시도
            try:
                r.start()
                break
            except (KISError, OSError) as ex:
                if attempt == 5:                    # 이 전략만 빼고 나머지는 계속 돈다
                    r.done = True
                    r.note.send(f'시작 실패, 오늘은 이 전략을 돌리지 않습니다 : {ex}')
                    break
                r.note.log(f'시작 준비 실패 ({attempt}/5) : {ex} → 30초 뒤 다시 시도')
                time.sleep(30)

    dart_check = DartCheck()
    dart_check.run(recent=True)                     # 어제 저녁 공시까지 채우기
    news_check = NewsCheck(client)
    board = LiveBoard(Notifier('LIVE_SLACK_CHANNEL'))    # 슬랙 메시지 하나를 1분마다 고쳐 쓰는 잔고판

    while True:
        now = datetime.now()
        if now.weekday() >= 5:
            print('주말에는 실행하지 않습니다.')
            return
        dart_check.run()                            # 10분마다 (v2 매수 시간에는 1분마다) 오늘 새 공시
        news_check.run(runners)                     # 뉴스 판정 그림자 기록 (따로 스레드, 매매에 안 씀)
        # 매수 시간인 장부 먼저: 모의 일괄 매도가 종목당 ~40초씩 걸려 짧은 매수 창(밤사이 15:18~15:20)을 놓친 적이 있음 (12/04)
        for r in sorted(runners, key=lambda r: not r.buying(now)):
            if r.done:
                continue
            try:
                r.step(datetime.now())              # 앞 장부가 오래 걸려도 지금 시각으로 판단
                if r.last_error:
                    r.note.send('오류에서 복구되어 계속 진행합니다.')
                r.last_error = ''
            except (KISError, OSError) as ex:       # 한 전략의 오류가 다른 전략을 멈추지 않게
                if str(ex) != r.last_error:
                    r.last_error = str(ex)
                    r.note.send(f'오류 : {ex}')
        board.run(runners, quotes)
        if all(r.done for r in runners) or hhmm(datetime.now()) >= market.at(config.STOP_TIME):
            for r in runners:
                if not r.done and r.broker.positions and not r.strategy.hold_overnight:
                    r.note.send('주의 : 종료 시각까지 팔지 못한 종목이 있습니다. 직접 확인하세요.')
                r.note.send('종료합니다.')
            board.run(runners, quotes, final=True)
            collect_minute_after_close(client, runners)
            return
        time.sleep(config.LOOP_SLEEP)


class DartCheck:
    """DART 공시를 장중에 주기적으로 저장 (처음 본 시각이 실제 공시 시각에 가깝도록). 실패해도 매매에 영향 없음

    전략 실행 전에 한 번 돌아서, 같은 바퀴의 모든 전략이 같은 공시 목록으로 판단한다.
    """
    EVERY = 600                                     # 초
    FAST = 60                                       # 장 마감 반전 매수 시간(평소 14:30 ~ 15:00)에는 1분마다

    def __init__(self):
        self.last = 0.0

    def run(self, recent=False):
        from strategies.close_reversal import CloseReversal
        lo, hi = (market.at(x) for x in CloseReversal.buy_window)
        every = self.FAST if lo <= hhmm(datetime.now()) < hi else self.EVERY
        if not recent and time.time() - self.last < every:
            return
        self.last = time.time()
        try:
            from tools.collect_dart import collect_dart, collect_recent
            collect_recent() if recent else collect_dart(quiet=True, full=False)
        except Exception as ex:
            print('DART 공시 저장 실패 :', ex)


class NewsCheck:
    """뉴스 판정 그림자 기록 (trader/news_filter.py). 매매에 쓰지 않고 data/news/YYYYMMDD.csv에 쌓기만 한다

    평소 20분마다 : 거래대금 상위 30종목(장 마감 반전 감시 목록과 같은 기준) + 보유 종목
    마감 45분 전 ~ 30분 전(평소 14:45 ~ 15:00) 3분마다 : 각 전략의 매수 후보 상위 5종목만
    네이버 검색은 따로 스레드에서 돌아 매매를 늦추지 않는다. 이전 검색이 아직 돌고 있으면 이번은 건너뛴다.
    거래대금 순위 조회(한국투자 API 1번)만 매매와 같은 흐름에서 한다 (같은 API를 두 스레드가 동시에 쓰지 않게).
    .env에 NAVER_CLIENT_ID, NAVER_CLIENT_SECRET이 없으면 아무것도 하지 않는다.
    """
    EVERY, FAST = 1200, 180                         # 초
    FAST_WINDOW = (-45, -30)                        # 장 시간 기준 분 (trader/market.py)
    TOP = 5

    def __init__(self, client):
        self.client = client
        self.keys = (os.getenv('NAVER_CLIENT_ID', '').strip(), os.getenv('NAVER_CLIENT_SECRET', '').strip())
        self.last = self.last_fast = 0.0
        self.thread, self.seen = None, None

    def codes(self, runners, now):
        """이번에 볼 {종목코드: 종목명}. 아직 때가 아니면 None"""
        lo, hi = (market.at(x) for x in self.FAST_WINDOW)
        if lo <= hhmm(now) < hi:
            if time.time() - self.last_fast < self.FAST:
                return None
            self.last_fast = time.time()
            return {c: r.symbols[c][0] for r in runners for c in r.picks[:self.TOP] if c in r.symbols}
        if time.time() - self.last < self.EVERY:
            return None
        self.last = time.time()
        from strategies.close_reversal import CloseReversal
        try:
            watch, _ = CloseReversal().universe(self.client)
        except (KISError, OSError) as ex:
            print('뉴스 감시 종목 조회 실패 :', ex)
            watch = {}
        held = {c: (p.get('name', c), p.get('kind', 'stock')) for r in runners for c, p in r.broker.positions.items()}
        return {c: name for c, (name, kind) in {**watch, **held}.items() if kind == 'stock'}

    def run(self, runners, now=None):
        if not config.NEWS_SHADOW or not all(self.keys) or (self.thread and self.thread.is_alive()):
            return
        now = now or datetime.now()
        try:
            codes = self.codes(runners, now)
        except Exception as ex:                     # 매매 흐름 안이라 어떤 오류도 밖으로 내보내지 않는다
            print('뉴스 감시 종목 고르기 실패 :', ex)
            return
        if not codes:
            return
        self.thread = threading.Thread(target=self.check, args=(codes, now), daemon=True)
        self.thread.start()

    def check(self, codes, now):
        try:
            from trader import news_filter
            if self.seen is None:
                self.seen = news_filter.load_seen(now.strftime('%Y%m%d'))
            news_filter.check(codes, *self.keys, self.seen, now=now)
        except Exception as ex:                     # 그림자 기록 실패가 매매에 영향 주지 않게
            print('뉴스 판정 기록 실패 :', ex)


def collect_minute_after_close(client, runners):
    """장 마감 1분 뒤 오늘 1분봉과 DART 공시를 저장한다. 당일 분봉은 그날만 받을 수 있어서 매일 쌓아 둔다

    마감 30분 뒤보다 늦게 끝났으면(프로그램을 늦게 켠 날 등) 건너뛴다. 그때는 tools/collect_minute.py를 직접 실행.
    """
    from tools.collect_minute import collect, default_codes
    from tools.collect_dart import collect_dart
    now, close = datetime.now(), market.hours()[1]
    if hhmm(now) >= market.shift(close, 30):
        return
    t = market.shift(close, 1)
    wait = (now.replace(hour=t // 100, minute=t % 100, second=0) - now).total_seconds()
    if wait > 0:
        print(f'{fmt(t)}까지 기다렸다가 오늘 분봉·공시를 저장합니다 ({wait / 60:.0f}분)')
        time.sleep(wait)
    held = {c for r in runners for c in r.broker.positions}
    today = now.strftime('%Y-%m-%d')                # 오늘 사고판 종목도 (장중에 팔아 보유에 없는 종목, 전광판 분봉용)
    for r in runners:
        try:
            with open(r.broker.trades_file, encoding='utf-8-sig') as f:
                held |= {row['code'] for row in csv.DictReader(f) if row['time'].startswith(today)}
        except (OSError, KeyError, AttributeError):
            pass
    try:
        collect(client, default_codes(client, held))
    except Exception as ex:                         # 분봉 저장 실패가 매매 기록에 영향 주지 않게
        print('분봉 저장 실패 :', ex)
    try:
        collect_dart()
    except Exception as ex:
        print('DART 공시 저장 실패 :', ex)
    try:                                            # 새 달이면 지난달 말 기준 대장주 바구니
        from trader import basket
        basket.ensure()
    except Exception as ex:
        print('대장주 바구니 만들기 실패 :', ex)
    try:                                            # 새 달이면 모멘텀 MAX 순위표 (달의 첫 거래일 장 마감 뒤)
        from strategies import momentum_max
        momentum_max.ensure()
    except Exception as ex:
        print('모멘텀 MAX 순위표 만들기 실패 :', ex)
    try:                                            # 팀 공유 폴더로 장부 내보내기 (.env에 TEAM_DIR 있을 때만)
        from tools import team_export
        team_export.run()
    except Exception as ex:
        print('팀 공유 실패 :', ex)


if __name__ == '__main__':
    try:
        main()
    except KISError as e:
        print('시작 실패 :', e)
        sys.exit(1)
    except KeyboardInterrupt:
        print('사용자가 중단했습니다. 장부(data/)는 그대로 남고, 모의투자 계좌의 보유 종목은 직접 확인하세요.')
