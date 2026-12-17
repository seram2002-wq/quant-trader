"""급등주 (프리즘 규칙) — 가상 장부, 2026-11-30 시작

프리즘(dragon1086/prism-insight)의 오후 배치 규칙을 문서 숫자로 다시 씀 (코드·프롬프트는 가져오지 않음).
일봉 재현(research/examples/surge_prism.py, docs 24절)은 8개 조합 모두 코스피 아래로 탈락.
그래도 돌리는 이유: 남은 가능성인 GPT 매수 판단이 나쁜 후보를 걸러 내는지 앞으로 확인 (과거 시험 불가).
v1(규칙만)과 v2(v1 + GPT 매수 판단)를 같은 후보·같은 매도로 나란히 돌려 GPT 몫만 비교한다.

매수 (15:00 하루 한 번 targets(), 신규 최대 3종목, 최대 10종목 × 종목당 자금 10%)
    15:00 판단이 한 번에 약 2 ~ 3분 걸린다 (한국투자 조회 1초 간격 × 약 120회, v2는 GPT 최대 150초 더). 15:15 매도·15:18 밤사이 매수 전에 끝남
    종목 범위 : 코스피·코스닥 거래대금 상위 30씩 (ETF 제외), 거래대금 100억↑, 시가총액 5000억↑, 등락 ±15% 이내
    트리거    : 거래량 급증(전일비 +30%, 종가>시가) / 갭 상승(+1%, 종가>시가) / 시총 대비 자금(종가>시가, 상승, 거래대금 ≥ 시총의 3%)
                일중 상승률(+3 ~ +15%) / 마감 강도(종가>시가, 상승, (현재-저가)/(고가-저가) ≥ 0.8)
                거래량 증가 횡보(|등락| ≤ 5%, 전일비 +50%, 20일선 × 0.97 이상)
                주도 업종(지난 20일 업종 평균 수익률 상위 2업종, 범위 안 종목끼리)
                역발상 가치(횡보·약세 국면만, 거래대금 상위 50, 상승, 100거래일 고점 대비 -40 ~ -15% (프리즘은 52주, 조회 수를 줄이려고 일봉 1쪽만 받음), PER·PBR 양수)
    순위      : 국면별 가중치 (트리거 점수 / 60일 상대강도 / 과열 회피), 후보끼리 백분위
    시장 국면 : KODEX 200 일봉 120일선·60일선·10일 수익률 (재현과 같은 규칙)
매도 (v1·v2 같음, 시간 제한 없음)
    손절 -7% (장중 아무 때나) / 15:05 ~ 15:15에 현재가를 종가로 보고:
    트레일링(고점 ≥ 매수가 +5% 뒤 고점 × 상승 국면 0.92·그 밖 0.95 × 0.995 이하) / 손실 중 50일선 × 0.995 이하
    / 추세 약화(매수 뒤 3일 연속 하락 + 거래량 ≥ 20일 평균 + 20일선 아래). 매수한 날은 손절만
GPT (v2·v3, trader/gpt.py, 둘이 합쳐 하루 GPT_LIMIT회 상한, 같은 날 같은 후보는 한 번만 묻고 답을 같이 씀)
    순위 상위 (남은 자리 + 2)종목에 종목별 자료(시세·추세·수급·공시·뉴스)를 주고 한 번씩 묻는다 → 진입 여부와 1 ~ 10점.
    진입이고 점수가 국면별 최소 점수(4·4·5·5·6) 이상인 종목만 산다. GPT가 실패하거나 상한·시간(150초)에 닿으면 그 종목은 사지 않는다.
"""
import os
import time
from datetime import datetime, timedelta

import numpy as np

from strategies.base import Strategy
from trader import market
from trader.symbols import is_etf

VALUE_MIN, MCAP_MIN, MAX_CHG = 1e10, 5e11, 0.15
DAILY_NEW, STOP, ACT, WICK = 3, 0.07, 0.05, 0.005
CONFIRM = -25                                   # 마감 25분 전(평소 15:05)부터 현재가를 종가로 보고 매도 판단
REGIMES = ['강한 상승', '보통 상승', '횡보', '보통 하락', '강한 하락']
MIX = {0: (0.20, 0.30, 0.15), 1: (0.25, 0.20, 0.20), 2: (0.20, 0.15, 0.30),
       3: (0.15, 0.15, 0.35), 4: (0.15, 0.15, 0.35)}
MIN_SCORE = [4, 4, 5, 5, 6]
GPT_LIMIT = 12                  # 급등주 v2·v3 합쳐 하루 (같은 후보는 한 번만 물음)
GPT_TIMEOUT, GPT_DEADLINE = 90, 240     # 한 번 / 전체 최대 초 (gemini-3.8-flash가 성공해도 33 ~ 42초라 45초면 자주 넘김, 12-17)
INDEX = '069500'                                # KODEX 200 (코스피 대신)
SHARED = {'day': None, 'hist': {}, 'regime': None, 'leaders': set(), 'value_rank': {}, 'sector': None, 'names': {},
          'scan': None, 'answers': {}}


def regime_of(closes):
    """일봉 종가 목록(오래된 순) → 국면 번호 0 ~ 4 (재현 research/examples/surge_prism.regime_of와 같은 규칙)"""
    k = np.asarray(closes, dtype=float)
    if len(k) < 120:
        return 2
    m60, m120, r10 = k[-60:].mean(), k[-120:].mean(), k[-1] / k[-11] - 1
    if k[-1] > m120 and m60 > m120 and k[-1] > m60 and r10 > 0.05:
        return 0
    if k[-1] < m120 and m60 < m120 and r10 < -0.05:
        return 4
    if k[-1] > m120 and k[-1] > m60:
        return 1
    if k[-1] < m120 and k[-1] < m60:
        return 3
    return 2


def history(client, code, today, pages=1):
    """오늘 전까지 일봉 (오래된 순), 한 쪽에 최대 100거래일. 종목은 1쪽(약 100일), 국면용 지수는 2쪽"""
    rows, end = [], (datetime.strptime(today, '%Y%m%d') - timedelta(days=1)).strftime('%Y%m%d')
    for _ in range(pages):
        got = client.get_daily(code, (datetime.strptime(end, '%Y%m%d') - timedelta(days=170)).strftime('%Y%m%d'), end)
        if not got:
            break
        rows = got + rows
        end = (datetime.strptime(got[0]['date'], '%Y%m%d') - timedelta(days=1)).strftime('%Y%m%d')
    return [r for r in rows if r['date'] < today and r['close'] > 0]


def features(info, quote):
    """현재가를 오늘 종가로 보고 계산한 값들"""
    rows, p = info['rows'], quote['price']
    c = [r['close'] for r in rows]
    pc, pv = c[-1], rows[-1]['volume']
    hi, lo, op = quote['high'], quote['low'], quote['open']
    ma20 = (sum(c[-19:]) + p) / 20
    ma50 = (sum(c[-49:]) + p) / 50 if len(c) >= 49 else None
    adr = np.mean([(r['high'] - r['low']) / r['close'] for r in rows[-20:]])
    return {
        'chg': p / pc - 1, 'gap': op / pc - 1 if op else 0.0, 'vr': quote['volume'] / pv if pv else 0.0,
        'cs': (p - lo) / (hi - lo) if hi > lo else None, 'ma20': ma20, 'ma50': ma50,
        'vma20': np.mean([r['volume'] for r in rows[-20:]]),
        'r20': p / c[-20] - 1 if len(c) >= 20 else 0.0, 'r30': p / c[-30] - 1 if len(c) >= 30 else 0.0,
        'r60': p / c[-60] - 1 if len(c) >= 60 else 0.0,
        'dd52': p / max(c[-249:] + [p]) - 1, 'ext': (p / ma20 - 1) / adr if adr else 0.0,
        'ratio': quote['value'] / quote['mcap'] if quote.get('mcap') else 0.0,
    }


def pct(values):
    """후보끼리 순위 백분위 (0 ~ 1, 클수록 큼)"""
    v = np.asarray(values, dtype=float)
    if len(v) == 1:
        return np.ones(1)
    return v.argsort().argsort() / (len(v) - 1)


class Surge(Strategy):
    name = '급등주'
    VERSION = 'v1'
    rebalance_time = -30        # 평소 15:00, 하루 한 번 targets()로 고름 (보유 종목은 계속 들고 감)
    intraday_exit = True
    hold_overnight = True
    quiet = True                # 슬랙은 매수·매도·오류, 잔고는 크게 움직일 때만
    report_move = 0.02          # 자본의 2% (1,000만 원이면 20만 원)

    def __init__(self):
        self.metrics = {}

    # ------------------------------------------------------------ 하루 한 번 자료
    def daily(self, client, today):
        if SHARED['day'] == today:
            return
        SHARED.update(day=today, hist={}, leaders=set(), value_rank={}, scan=None, answers={})
        idx = history(client, INDEX, today, pages=2)
        SHARED['regime'] = regime_of([r['close'] for r in idx])
        if SHARED['sector'] is None:
            from research.data import load_sectors
            SHARED['sector'] = load_sectors()
        self.log(f'시장 국면 : {REGIMES[SHARED["regime"]]} (KODEX 200 일봉)')

    def rows_of(self, client, code, today):
        if code not in SHARED['hist']:
            SHARED['hist'][code] = history(client, code, today)
        return SHARED['hist'][code]

    def scan(self, client, today):
        """감시 종목 · 일봉 · 현재가를 한 번에 (v1·v2가 같이 씀). [(code, info, quote, reason)]"""
        if SHARED['scan'] is not None:
            for code, info, quote, reason in SHARED['scan']:
                self.should_buy(info, quote)            # 내 metrics 채우기
            return SHARED['scan']
        rows = client.get_trade_value_rank('0001') + client.get_trade_value_rank('1001')
        rows = sorted({r['code']: r for r in rows if not is_etf(r['name'])}.values(), key=lambda r: -r['value'])
        SHARED['value_rank'] = {r['code']: i + 1 for i, r in enumerate(rows)}
        SHARED['names'].update({r['code']: r['name'] for r in rows})
        sec, r20 = SHARED['sector'] or {}, {}
        for r in rows:                          # 주도 업종: 범위 안 종목의 지난 20일 수익률 업종 평균 상위 2
            c = [x['close'] for x in self.rows_of(client, r['code'], today)]
            if len(c) >= 21 and sec.get(r['code']):
                r20.setdefault(sec[r['code']], []).append(c[-1] / c[-21] - 1)
        avg = sorted(((np.mean(v), s) for s, v in r20.items() if s != '기타'), reverse=True)
        SHARED['leaders'] = {s for _, s in avg[:2]}
        cands = []
        for r in rows:
            info = self.prepare(client, r['code'], today)
            if info is None:
                continue
            quote = client.get_price(r['code'])
            reason = self.should_buy(info, quote)
            if reason:
                cands.append((r['code'], info, quote, reason))
        SHARED['scan'] = cands
        self.log(f'급등주 후보 {len(cands)} / {len(rows)}종목, 주도 업종 {", ".join(sorted(SHARED["leaders"])) or "없음"}')
        return cands

    def choose(self, client, ranked, left):
        """순위대로 left개 (v2는 GPT가 거름). [(code, info, quote, reason)]"""
        return ranked[:left]

    def targets(self, client, holdings, max_positions):
        today = datetime.now().strftime('%Y%m%d')
        self.daily(client, today)
        keep = [{'code': c, 'name': p.get('name', c), 'kind': 'stock', 'reason': '보유'} for c, p in holdings.items()]
        left = min(DAILY_NEW, max_positions - len(holdings))
        ranked = [c for c in self.rank(self.scan(client, today)) if c[0] not in holdings]
        new = self.choose(client, ranked, left) if left > 0 else []
        report = (f'{self.name} {self.VERSION} {datetime.now():%H:%M} 판단 : 국면 {REGIMES[SHARED["regime"]]}, '
                  f'후보 {len(ranked)}, 매수 {", ".join(c[1]["name"] for c in new) or "없음"}')
        return keep + [{'code': c[0], 'name': c[1]['name'], 'kind': 'stock', 'reason': c[3]} for c in new], report

    def prepare(self, client, code, today):
        self.daily(client, today)
        rows = self.rows_of(client, code, today)
        return {'rows': rows, 'name': SHARED['names'].get(code, code)} if len(rows) >= 60 else None

    def describe(self, info):
        return ''

    # ------------------------------------------------------------ 매수
    def triggers(self, code, f, quote):
        up, rising = quote['price'] > quote['open'] > 0, f['chg'] >= 0
        out = []
        if f['vr'] >= 1.3 and up:
            out.append('거래량 급증')
        if f['gap'] >= 0.01 and up:
            out.append('갭 상승')
        if up and rising and f['ratio'] >= 0.03:
            out.append('시총 대비 자금')
        if 0.03 <= f['chg'] <= MAX_CHG:
            out.append('일중 상승률')
        if up and rising and f['cs'] is not None and f['cs'] >= 0.8:
            out.append('마감 강도')
        if abs(f['chg']) <= 0.05 and f['vr'] >= 1.5 and quote['price'] >= 0.97 * f['ma20']:
            out.append('거래량 증가 횡보')
        if (SHARED['sector'] or {}).get(code) in SHARED['leaders']:
            out.append('주도 업종')
        if (SHARED['regime'] >= 2 and SHARED['value_rank'].get(code, 99) <= 50 and f['chg'] > 0
                and -0.40 <= f['dd52'] <= -0.15 and quote.get('per', 0) > 0 and quote.get('pbr', 0) > 0):
            out.append('역발상 가치')
        return out

    def should_buy(self, info, quote):
        if quote['price'] <= 0 or quote['value'] < VALUE_MIN or quote.get('mcap', 0) < MCAP_MIN:
            return None
        f = features(info, quote)
        if abs(f['chg']) > MAX_CHG:
            return None
        hits = self.triggers(quote['code'], f, quote)
        if not hits:
            return None
        self.metrics[quote['code']] = (f, hits)
        return '트리거: ' + ', '.join(hits)

    def rank(self, candidates):
        """프리즘 혼합 순위 (트리거 점수 / 상대강도 / 과열 회피), 후보끼리"""
        if not candidates:
            return []
        fs = [self.metrics[c[0]][0] for c in candidates]
        n_hits = [len(self.metrics[c[0]][1]) for c in candidates]
        comp = (pct(n_hits) + pct([f['chg'] for f in fs]) + pct([f['vr'] for f in fs])) / 3
        rs = pct([f['r60'] for f in fs])
        ext = np.clip([(6 - f['ext']) / 4 for f in fs], 0, 1)
        w = MIX[SHARED['regime'] if SHARED['regime'] is not None else 2]
        score = (w[0] * comp + w[1] * rs + w[2] * ext) / sum(w)
        return [candidates[i] for i in np.argsort(-score, kind='stable')]

    # ------------------------------------------------------------ 매도
    def should_sell(self, info, position, quote, now=None):
        p, avg = quote['price'], position['avg_price']
        if p <= 0:
            return None
        if p <= avg * (1 - STOP):
            return f'손절 : 매입가 대비 {p / avg - 1:+.1%}'
        now = now or datetime.now()
        bought = position.get('time', '')[:10].replace('-', '')
        if bought == now.strftime('%Y%m%d') or not info or now.hour * 100 + now.minute < market.at(CONFIRM):
            return None
        rows = info['rows']
        after = [r for r in rows if r['date'] > bought]
        peak = max([position.get('high') or avg, avg] + [r['high'] for r in after])
        f = features(info, quote)
        bull = SHARED['regime'] in (0, 1)
        band = 0.92 if bull else 0.95
        if peak >= avg * (1 + ACT) and p <= peak * band * (1 - WICK):
            return f'트레일링 : 고점 {peak:,.0f} 대비 {p / peak - 1:+.1%} (기준 {band - 1:+.0%})'
        c = [r['close'] for r in rows]
        k = next((i for i, r in enumerate(rows) if r['date'] >= bought), len(rows))
        ma50_at = lambda i: np.mean(c[i - 49:i + 1]) if i >= 49 else None      # noqa: E731
        above50 = (k < len(rows) and ma50_at(k) is not None and c[k] >= ma50_at(k)) or any(
            ma50_at(i) is not None and c[i] > ma50_at(i) for i in range(k + 1, len(rows)))
        if f['ma50'] and above50 and p < avg and p <= f['ma50'] * (1 - WICK):
            return f'50일선 이탈 (손실 중, 50일선 {f["ma50"]:,.0f})'
        closes = [r['close'] for r in rows if r['date'] >= bought] + [p]
        if (len(closes) >= 4 and all(closes[-i] < closes[-i - 1] for i in (1, 2, 3))
                and quote['volume'] >= f['vma20'] and p < f['ma20']):
            return '추세 약화 : 3일 연속 하락 + 거래량 증가 + 20일선 아래'
        return None


SYSTEM = """너는 한국 주식 스윙 매매 심사역이다. 1 ~ 4주 보유를 전제로, 아래 종목을 오늘 종가 부근에 새로 살지 정한다.
매도 규칙은 정해져 있다: 매입가 -7% 손절, 고점 +5% 뒤 고점 대비 -5 ~ -8% 트레일링, 손실 중 50일선 이탈, 3일 연속 하락 추세 약화.
판단은 주어진 자료만 근거로 하고, 자료에 없는 사실(특히 오늘 이후 주가)을 추측하지 마라.
이 후보들은 '오른 종목' 규칙으로 뽑혀서 과거 시험에서는 그대로 사면 손해였다. 추격 매수의 함정을 걸러 내는 것이 너의 일이다.
점수 기준 (1 ~ 10): 9 ~ 10 실적·수급·추세·촉매가 모두 뒷받침, 7 ~ 8 대부분 뒷받침, 5 ~ 6 근거가 반반,
3 ~ 4 과열·일회성 재료·수급 이탈 등 약점이 큼, 1 ~ 2 악재 공시나 뚜렷한 위험.
"자료 부족"만으로는 거르지 말고, 구체적인 약점이 있을 때 거른다. 답은 한국어로 짧게."""

SCHEMA = {
    'type': 'object',
    'properties': {
        'enter': {'type': 'boolean'},
        'score': {'type': 'integer', 'minimum': 1, 'maximum': 10},
        'rationale': {'type': 'string', 'description': '진입/미진입 근거 2 ~ 4문장, 자료의 숫자를 인용'},
        'risks': {'type': 'string', 'description': '가장 큰 위험 1 ~ 2개'},
        'valuation': {'type': 'string', 'description': 'PER·PBR·시가총액으로 본 가격 수준 한 문장'},
        'sector_view': {'type': 'string', 'description': '업종 흐름과 이 종목의 위치 한 문장'},
    },
    'required': ['enter', 'score', 'rationale', 'risks', 'valuation', 'sector_view'],
    'additionalProperties': False,
}


def recent_disclosures(code, today, days=30, limit=10):
    from trader.disclosures import read
    out, d = [], datetime.strptime(today, '%Y%m%d').date()
    for i in range(days + 1):
        for r in read(d - timedelta(days=i)):
            if r.get('stock_code') == code:
                out.append(f"{r.get('rcept_dt', '')} {r.get('report_nm', '').strip()}")
    return out[:limit]


def recent_news(name, limit=5):
    """네이버 뉴스 최신 제목 (개인 용도, 저장은 GPT 기록 안에만). 키가 없거나 실패하면 빈 목록"""
    import os
    import requests
    from trader.news_filter import API_URL, clean
    cid, secret = os.getenv('NAVER_CLIENT_ID', '').strip(), os.getenv('NAVER_CLIENT_SECRET', '').strip()
    if not cid or not secret:
        return []
    try:
        res = requests.get(API_URL, timeout=5, params={'query': name, 'display': limit, 'sort': 'date'},
                           headers={'X-NCP-APIGW-API-KEY-ID': cid, 'X-NCP-APIGW-API-KEY': secret})
        return [f"{i.get('pubDate', '')[5:16]} {clean(i.get('title'))}" for i in res.json().get('items', [])][:limit]
    except Exception:
        return []


class SurgeGpt(Surge):
    """v1 + GPT 매수 판단 (같은 후보·같은 순위·같은 매도, 사는 종목만 GPT가 거름) — 2026-11-30 시작
    v3(재진입)는 아래 SurgeReentry"""
    VERSION = 'v2'

    def facts(self, code, name, f, hits, quote, flow):
        sec = (SHARED['sector'] or {}).get(code, '모름')
        lines = [
            f'종목: {name}({code}), 업종 {sec}, 시장 국면 {REGIMES[SHARED["regime"]]}, 주도 업종(규칙) {", ".join(sorted(SHARED["leaders"])) or "없음"}',
            f'뽑힌 이유(트리거): {", ".join(hits)}',
            f'오늘(15시 무렵): 현재가 {quote["price"]:,}원, 전일 대비 {f["chg"]:+.1%}, 시가 대비 갭 {f["gap"]:+.1%}, '
            f'거래대금 {quote["value"] / 1e8:,.0f}억, 거래량 전일비 {f["vr"]:.1f}배',
            f'가격 수준: 시가총액 {quote.get("mcap", 0) / 1e12:.2f}조, PER {quote.get("per", 0):.1f}, PBR {quote.get("pbr", 0):.2f}',
            f'추세: 20일선 대비 {quote["price"] / f["ma20"] - 1:+.1%}, '
            + (f'50일선 대비 {quote["price"] / f["ma50"] - 1:+.1%}, ' if f['ma50'] else '')
            + f'20일 {f["r20"]:+.1%}, 60일 {f["r60"]:+.1%}, 100거래일 고점 대비 {f["dd52"]:+.1%}, 20일선 이격 {f["ext"]:.1f} ADR',
            f'외국인 순매수(최근 5일, 주): {flow or "자료 없음"}',
        ]
        return '\n'.join(lines)

    def choose(self, client, ranked, left):
        """순위 상위 (left + 2)종목을 GPT에 하나씩 묻고, 통과한 종목을 순위대로 left개.
        15:15 일괄 매도·15:18 밤사이 매수를 늦추지 않게 전체 GPT_DEADLINE초가 지나면 더 묻지 않는다"""
        regime, started, chosen = SHARED['regime'], time.time(), []
        if not (os.getenv('GEMINI_API_KEY', '').strip() or os.getenv('OPENAI_API_KEY', '').strip()):   # GPT 끔: 묻지 않고 안 삼
            self.log('GPT 꺼짐 (.env에 GEMINI_API_KEY·OPENAI_API_KEY 없음) : 오늘 새로 사지 않음')
            return []
        for code, info, quote, reason in ranked[:left + 2]:
            if len(chosen) >= left or time.time() - started > GPT_DEADLINE:
                break
            key = (code, reason)                    # v2·v3가 같은 날 같은 후보를 다시 묻지 않게 (같은 질문 → 같은 답 재사용)
            a = SHARED['answers'].get(key)
            if a is None:
                a = self.ask_one(client, code, info, quote, reason, regime)
                if a is None:
                    continue
                SHARED['answers'][key] = a
            name = info['name']
            ok = bool(a['enter']) and a['score'] >= MIN_SCORE[regime]
            self.log(f'GPT {name}({code}) : {"진입" if ok else "거름"} {a["score"]}점 - {a["rationale"][:80]}')
            if ok:
                chosen.append((code, info, quote, f'{reason} · GPT {a["score"]}점: {a["rationale"][:60]}'))
        return chosen

    def ask_one(self, client, code, info, quote, reason, regime):
        from trader import gpt
        f, hits = self.metrics[code]
        try:
            flow = ', '.join(f"{r['date'][4:]} {r['foreign']:+,}" for r in client.get_ohlc(code)[:5])
        except Exception:
            flow = ''
        name = info['name']
        disc, news = recent_disclosures(code, datetime.now().strftime('%Y%m%d')), recent_news(name)
        user = (self.facts(code, name, f, hits, quote, flow)
                + '\n최근 30일 공시: ' + ('; '.join(disc) if disc else '없음')
                + '\n최근 뉴스 제목: ' + ('; '.join(news) if news else '없음'))
        try:
            return gpt.ask(SYSTEM, user, SCHEMA, 'surge_buy', tag='surge', limit=GPT_LIMIT, timeout=GPT_TIMEOUT,
                           extra={'code': code, 'name': name, 'regime': REGIMES[regime], 'version': self.VERSION})
        except Exception as ex:
            self.notify(f'GPT {name}({code}) 실패 (이 종목은 안 삼) : {str(ex)[:200]}')   # 슬랙에도, 바로 알 수 있게
            return None


# ---------------------------------------------------------------- v3: 재진입
# v3 = v2 + 재진입 (프리즘 docs/REENTRY_V3_LIVE_ko.md 2절을 줄여서 다시 씀) — 2026-11-30 시작
#
# 등록   : 이 장부에서 손절(-7% 또는 재진입 손절선)로 판 종목. 기준 가격 L = 매수 전 20거래일 종가 중 매수가보다 낮은
#          가장 높은 값 (= 돌파했던 가격대, 프리즘은 GPT 시나리오의 지지선). 그런 값이 없으면 등록 안 함.
#          프리즘의 "보류·차단 종목" 등록과 "2차 지지(SS)" 병행 기록은 뺌
# 감시   : 손절한 날부터 최대 60거래일, 최대 3번 다시 삼. 종가 < L × 0.97이면 5거래일 흔들기 확인 기간:
#          그 안에 종가 ≥ L이면 정상 감시로, 종가 < L × 0.90이면 끝(deep), 5일 동안 회복 못 하면 끝(expire)
# 신호 (15:00 현재가를 종가로)
#          재돌파   : 감시 중 L 아래 종가가 있었고, 전일 종가 ≤ L < 현재가 ≤ L × 1.03
#          눌림 지지: 전일 종가 ≥ L, 오늘 저가 L × 0.97 ~ 1.03, 현재가 L ~ L × 1.05,
#                     목표(직전 60거래일 고가까지 거리의 80%) 손익비 ≥ 국면 기준(1.0·1.2·1.3·1.5·1.8)
#          흔들기 후 회복 (확인 기간 안에서는 이것만): L < 현재가 ≤ L × 1.05, 추정 오늘 거래량(지금 ÷ 0.85) ≥ 20일 평균
# 손절   : 재돌파·눌림 = max(L × 0.97과 진입 × 0.90 중 큰 값, 진입 × (1 - 국면 최대 손절폭 7·7·6·5·5%))
#          흔들기 후 회복 = max(흔들기 저점 × 0.99, 진입 × (1 - 국면 최대 손절폭)). 장중 손절선 × 0.995 이하면 매도
# 그 밖  : 하루 최대 2종목(정규 매수 3종목과 별도), 손절 다음 거래일은 쉼(흔들기 후 회복은 예외), 보유 중이면 안 삼.
#          GPT 재점검을 정규 매수와 같은 질문으로 거침. 매수 뒤 다른 매도 규칙은 v1과 같음
import json  # noqa: E402
from pathlib import Path  # noqa: E402

REENTRY_DAILY, REENTRY_TRIES, REENTRY_DAYS, VOLUME_SHARE = 2, 3, 60, 0.85
RR_FLOOR = [1.0, 1.2, 1.3, 1.5, 1.8]
MAX_LOSS = [0.07, 0.07, 0.06, 0.05, 0.05]
DATA = Path(__file__).resolve().parent.parent / 'data'


def reference_level(rows, bought, avg):
    """매수 전 20거래일 종가 중 매수가보다 낮은 가장 높은 값 (없으면 None)"""
    before = [r['close'] for r in rows if r['date'] < bought][-20:]
    below = [c for c in before if c < avg]
    return max(below) if below else None


def campaign(rows, L, start):
    """start(손절일, 포함)부터 확정 일봉으로 감시 상태 재생. {'ended', 'window', 'window_low', 'below', 'days'}"""
    st = {'ended': None, 'window': None, 'window_low': None, 'below': False, 'days': 0}
    for r in [r for r in rows if r['date'] >= start]:
        c = r['close']
        st['days'] += 1
        if st['days'] > REENTRY_DAYS + 1:
            st['ended'] = 'horizon'
            break
        if st['window'] is not None:
            st['window'] += 1
            st['window_low'] = min(st['window_low'], r['low'])
            if c >= L:
                st['window'], st['window_low'] = None, None
            elif c < L * 0.90:
                st['ended'] = 'deep'
                break
            elif st['window'] >= 5:
                st['ended'] = 'expire'
                break
        elif c < L * 0.97:
            st['window'], st['window_low'] = 0, r['low']
        if c < L:
            st['below'] = True
    return st


def reentry_signal(rows, L, st, quote, regime):
    """(신호 이름, 손절선) 또는 None. 현재가를 오늘 종가로 본다"""
    p, lo = quote['price'], quote['low']
    prev = rows[-1]['close']
    max_loss = MAX_LOSS[regime]
    if st['window'] is not None:
        vma20 = np.mean([r['volume'] for r in rows[-20:]])
        if L < p <= L * 1.05 and quote['volume'] / VOLUME_SHARE >= vma20:
            return '흔들기 후 회복', max(min(st['window_low'], lo) * 0.99, p * (1 - max_loss))
        return None
    stop = max(max(L * 0.97, p * 0.90), p * (1 - max_loss))
    if st['below'] and prev <= L < p <= L * 1.03:
        return '재돌파', stop
    if prev >= L and L * 0.97 <= lo <= L * 1.03 and L <= p <= L * 1.05:
        res = max(r['high'] for r in rows[-60:])
        if res > p > stop and (0.8 * (res - p)) / (p - stop) >= RR_FLOOR[regime]:
            return '눌림 지지', stop
    return None


class SurgeReentry(SurgeGpt):
    """v2 + 재진입 (손절한 종목을 기준 가격 재돌파·눌림 지지·흔들기 후 회복 때 다시 삼, GPT 재점검) — 2026-11-30 시작"""
    VERSION = 'v3'
    book = 'paper_surge_v3'             # 실행기가 config의 장부 이름으로 바꿔 끼운다

    def state_path(self):
        return DATA / self.book / 'reentry.json'

    def load(self):
        p = self.state_path()
        return json.loads(p.read_text(encoding='utf-8')) if p.exists() else {'watches': [], 'stops': {}}

    def save(self, st):
        p = self.state_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding='utf-8')

    def should_sell(self, info, position, quote, now=None):
        st = self.load()
        code, p = quote['code'], quote['price']
        stop = st['stops'].get(code)
        if stop and 0 < p <= stop * (1 - WICK):
            reason = f'재진입 손절 : 손절선 {stop:,.0f} 아래 (매입가 대비 {p / position["avg_price"] - 1:+.1%})'
        else:
            reason = super().should_sell(info, position, quote, now)
        if reason:
            self.on_exit(st, code, position, info, reason, (now or datetime.now()).strftime('%Y%m%d'))
        return reason

    def on_exit(self, st, code, position, info, reason, today):
        """판 종목 정리: 재진입 포지션이면 그 시도를 닫고, 처음 산 종목이 손절이면 감시 등록"""
        stop = st['stops'].pop(code, None)
        stopped = reason.startswith(('손절', '재진입 손절'))
        live = [w for w in st['watches'] if w['code'] == code and not w.get('ended')]
        if stop is not None and live:
            live[-1]['attempts'][-1].update(exit=today, stopped=stopped)
        elif stopped and info and not live:
            bought = position.get('time', '')[:10].replace('-', '')
            L = reference_level(info['rows'], bought, position['avg_price'])
            if L:
                st['watches'].append({'code': code, 'name': position.get('name', code), 'L': L,
                                      'start': today, 'attempts': []})
                self.log(f'재진입 감시 등록 : {position.get("name", code)}({code}) 기준 가격 {L:,.0f}')
        self.save(st)

    def reentries(self, client, holdings, today, limit):
        """오늘 재진입 신호 [(code, info, quote, reason, stop)], 최대 limit개"""
        st, out = self.load(), []
        regime = SHARED['regime']
        for w in st['watches']:
            if w.get('ended') or w['code'] in holdings or len(out) >= limit or w['start'] == today:
                continue                                        # 손절한 날은 감시 시작 전
            rows = self.rows_of(client, w['code'], today)
            c = campaign(rows, w['L'], w['start'])
            if c['ended']:
                w['ended'] = c['ended']
                self.log(f'재진입 감시 끝 : {w["name"]}({w["code"]}) {c["ended"]}')
                continue
            tries = w['attempts']
            if len(tries) >= REENTRY_TRIES or (tries and tries[-1].get('exit') in (None, today)):
                continue                                        # 들고 있거나 오늘 판 종목
            quote = client.get_price(w['code'])
            sig = reentry_signal(rows, w['L'], c, quote, regime)
            if not sig:
                continue
            rested = not (tries and tries[-1].get('stopped') and tries[-1]['exit'] == rows[-1]['date'])
            if not rested and sig[0] != '흔들기 후 회복':
                continue                                        # 손절 다음 거래일은 쉼
            info = {'rows': rows, 'name': w['name']}
            n = len(tries) + 1
            self.metrics[w['code']] = (features(info, quote), [f'재진입 {sig[0]} {n}/{REENTRY_TRIES}'])
            reason = f'재진입 {sig[0]} ({n}/{REENTRY_TRIES}번째, 기준 가격 {w["L"]:,.0f}, 손절선 {sig[1]:,.0f})'
            out.append((w['code'], info, quote, reason, sig[1]))
        self.save(st)
        return out

    def targets(self, client, holdings, max_positions):
        keep_new, report = super().targets(client, holdings, max_positions)
        today = datetime.now().strftime('%Y%m%d')
        taken = {t['code'] for t in keep_new}
        left = min(REENTRY_DAILY, max_positions - len(taken))
        sigs = self.reentries(client, taken, today, left + 2) if left > 0 else []
        stops = {s[0]: s[4] for s in sigs}
        chosen = self.choose(client, [s[:4] for s in sigs], left) if sigs else []
        st = self.load()
        for code, info, quote, reason in chosen:
            st['stops'][code] = stops[code]
            w = [w for w in st['watches'] if w['code'] == code and not w.get('ended')][-1]
            w['attempts'].append({'date': today, 'signal': reason, 'stop': stops[code]})
        self.save(st)
        report += f', 재진입 신호 {len(sigs)}, 재진입 매수 {", ".join(c[1]["name"] for c in chosen) or "없음"}'
        return keep_new + [{'code': c[0], 'name': c[1]['name'], 'kind': 'stock', 'reason': c[3]} for c in chosen], report
