"""개인 페이지 (프리즘 대시보드 틀): 대시보드 · AI 판단 · 거래 내역 · 관심 종목 · 인사이트 · 운영 보고서. 이 PC에서만 열린다

    python -m tools.personal           http://localhost:8643 을 연다 (팀 전광판 8642와 따로)

자료는 data/<장부>/의 trades.csv·state.json, v3 후보는 data/paper_close_reversal_v3/decisions/YYYYMMDD.csv.
장부 설명은 docs/strategy_versions.md 표의 '바꾼 것' 칸을 그대로 쓴다 (설명을 한 곳에서만 고치게).
평가액은 보유 종목의 마지막 저장 분봉 종가 기준 (장 마감 뒤 run.py가 저장). 분봉이 없으면 매입가. 장중 실시간은 슬랙 잔고판.
"""
import importlib
import json
import os
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import config                                        # noqa: E402
from tools.dashboard import bars, trades             # noqa: E402
from tools.team_export import books as list_books    # noqa: E402

DATA = Path(os.getenv('QT_DATA') or ROOT / 'data')     # VM에서는 윈도우 data 폴더를 읽기 전용 공유 폴더로 (서버 공부 3블록)
RESULTS = Path(os.getenv('QT_RESULTS') or ROOT / 'results')
DOC = ROOT / 'docs' / 'strategy_versions.md'
PAGE = Path(__file__).with_name('personal.html')
V3 = 'paper_close_reversal_v3'


def live_strategies():
    """config.STRATEGIES를 매번 다시 읽는다 (서버를 켜 둔 채 config에 장부를 넣어도 보이게)"""
    return importlib.reload(config).STRATEGIES


def descriptions(doc=DOC):
    """{장부: 바꾼 것} docs 표의 `장부` 칸과 '바꾼 것' 칸"""
    out = {}
    for line in doc.read_text(encoding='utf-8').splitlines() if doc.exists() else []:
        cells = [c.strip() for c in line.strip().strip('|').split('|')]
        if len(cells) >= 5 and cells[2].startswith('`'):
            out[cells[2].strip('`')] = cells[4]
    return out


def last_close(code, root=DATA):
    """(종가, 날짜) 가장 최근에 저장된 분봉의 마지막 종가. 없으면 (None, '')"""
    for d in sorted((p for p in (root / 'minute').glob('2*') if p.is_dir()), reverse=True):
        f = d / f'{code}.csv'
        if f.exists():
            close = pd.read_csv(f, usecols=['close'])['close']
            if len(close):
                return float(close.iloc[-1]), d.name
    return None, ''


def book_data(book, label, account, capital, day, root=DATA, desc=''):
    t = trades(book, root)
    sells = t[t['side'] == 'SELL']
    profit = pd.to_numeric(sells['profit'], errors='coerce').fillna(0)
    path = root / book / 'state.json'
    state = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    cash = state.get('cash', capital)
    pos = [{'code': c, 'name': p.get('name', c), 'qty': p['qty'], 'avg_price': p['avg_price'],
            'since': p.get('time', '')} for c, p in state.get('positions', {}).items()]
    for p in pos:
        close, on = last_close(p['code'], root)
        p['price'], p['price_day'] = (close, on) if close else (p['avg_price'], '')
    equity = cash + sum(p['qty'] * p['price'] for p in pos)
    today = t[t['day'] == day]
    day_profit = pd.to_numeric(today.loc[today['side'] == 'SELL', 'profit'], errors='coerce').fillna(0)
    return {
        'book': book, 'label': label, 'account': account, 'capital': capital, 'desc': desc,
        'equity': equity, 'ret': equity / capital - 1, 'positions': pos,
        'closed': len(sells), 'wins': int((profit > 0).sum()), 'realized': float(profit.sum()),
        'day_realized': float(day_profit.sum()),
        'trades': [{'hhmm': r.hhmm, 'side': r.side, 'code': r.code, 'name': r.name, 'qty': int(r.qty),
                    'price': float(r.price), 'profit': None if pd.isna(r.profit) else float(r.profit),
                    'reason': '' if pd.isna(r.reason) else str(r.reason)}
                   for r in today.itertuples()],
    }


def candidates(day, root=DATA):
    """v3가 그날 본 후보, 종목마다 마지막 판단 하나 (통과 여부와 이유)"""
    path = root / V3 / 'decisions' / f'{day}.csv'
    if not path.exists():
        return []
    d = pd.read_csv(path, dtype={'code': str}, encoding='utf-8-sig').drop_duplicates('code', keep='last')
    return [{'hhmm': str(r.time)[:5], 'code': r.code, 'name': r.name, 'sector': r.sector,
             'r_open': float(r.r_open), 'spread': None if pd.isna(r.spread) else float(r.spread),
             'passed': bool(r.passed), 'why': '' if pd.isna(r.why) else str(r.why)}
            for r in d.sort_values('r_open').itertuples()]


def gpt_calls(day, root=DATA):
    """그날 GPT 판단 (data/gpt/YYYYMMDD.jsonl, trader/gpt.py가 남김)"""
    path = root / 'gpt' / f'{day}.jsonl'
    out = []
    for line in path.read_text(encoding='utf-8').splitlines() if path.exists() else []:
        r = json.loads(line)
        a = r.get('answer') or {}
        out.append({'time': r['time'][11:16], 'tag': r['tag'], 'code': r['extra'].get('code', ''),
                    'name': r['extra'].get('name', ''), 'regime': r['extra'].get('regime', ''),
                    'enter': a.get('enter'), 'score': a.get('score'), 'rationale': a.get('rationale', ''),
                    'risks': a.get('risks', ''), 'valuation': a.get('valuation', ''),
                    'sector_view': a.get('sector_view', ''), 'error': r.get('error'),
                    'check': r['extra'].get('version') == '사후 확인'})   # 장 마감 뒤 확인용 (매매에 안 씀)
    return out


def data(day=None, root=DATA, strategies=None, doc=DOC):
    bs = list_books(strategies or live_strategies())
    days = sorted({d for b in bs for d in trades(b['book'], root)['day']}
                  | {p.stem for p in (root / 'gpt').glob('*.jsonl')}, reverse=True)
    day = day or (days[0] if days else '')
    desc = descriptions(doc)
    return {'day': day, 'days': days, 'candidates': candidates(day, root), 'gpt': gpt_calls(day, root),
            'books': [book_data(b['book'], b['label'], b['account'], b['capital'], day, root,
                                desc.get(b['book'], '')) for b in bs]}


def gpt_index(root=DATA):
    """{(날짜, 종목): GPT 답} 모든 날 (거래 내역에 매수 근거 전문을 붙이려고)"""
    out = {}
    for p in sorted((root / 'gpt').glob('*.jsonl')):
        for line in p.read_text(encoding='utf-8').splitlines():
            r = json.loads(line)
            if r.get('answer'):
                out[(p.stem, r['extra'].get('code', ''))] = r['answer']
    return out


def paired(book, root=DATA):
    """매수·매도를 종목별로 짝지은 거래 (한 종목은 한 번에 하나만 보유하는 장부라 순서대로 짝지음)"""
    t = trades(book, root)
    open_, out = {}, []
    for r in t.itertuples():
        if r.side == 'BUY':
            open_[r.code] = r
        elif r.code in open_:
            b = open_.pop(r.code)
            cost = float(b.amount) + float(b.fee)
            profit = float(r.profit) if not pd.isna(r.profit) else 0.0
            out.append({'code': r.code, 'name': r.name, 'buy_time': b.time, 'sell_time': r.time,
                        'buy_price': float(b.price), 'sell_price': float(r.price), 'qty': int(r.qty),
                        'profit': profit, 'ret': profit / cost if cost else 0.0,
                        'days': (pd.Timestamp(r.time).normalize() - pd.Timestamp(b.time).normalize()).days,
                        'buy_reason': '' if pd.isna(b.reason) else str(b.reason),
                        'sell_reason': '' if pd.isna(r.reason) else str(r.reason)})
    return out


def stats(rows):
    if not rows:
        return {'n': 0}
    p = [r['profit'] for r in rows]
    win, loss = [r['ret'] for r in rows if r['profit'] > 0], [r['ret'] for r in rows if r['profit'] <= 0]
    gain, lost = sum(x for x in p if x > 0), -sum(x for x in p if x <= 0)
    return {'n': len(rows), 'win_rate': len(win) / len(rows), 'avg_win': sum(win) / len(win) if win else 0,
            'avg_loss': sum(loss) / len(loss) if loss else 0, 'pf': gain / lost if lost else None,
            'profit': sum(p), 'avg_days': sum(r['days'] for r in rows) / len(rows)}


def exit_kind(reason):
    """매도 사유 앞부분, 숫자는 지움 ('손절 : ...' → '손절', '전날 밤 SOXX +3.53% → 9:02 매도' → '전날 밤 SOXX → 9:02 매도')"""
    kind = re.sub(r'\s*[+-]\d[\d.,]*%', '', reason.split(' :')[0].split(' (')[0])
    return kind.strip() or '모름'


def history(root=DATA, strategies=None):
    """거래 내역 탭: 장부별 요약 + 짝지은 거래 (GPT 근거 전문 포함) + 매도 사유별 성적(인사이트 탭)"""
    g = gpt_index(root)
    books, all_rows = [], []
    for b in list_books(strategies or live_strategies()):
        rows = paired(b['book'], root)
        for r in rows:
            r['book'], r['label'] = b['book'], b['label']
            r['gpt'] = g.get((r['buy_time'][:10].replace('-', ''), r['code']))
        kinds = {}
        for r in rows:
            kinds.setdefault(exit_kind(r['sell_reason']), []).append(r)
        books.append({'book': b['book'], 'label': b['label'], 'stats': stats(rows),
                      'exits': [{'kind': k, **stats(v)} for k, v in sorted(kinds.items(), key=lambda x: -len(x[1]))]})
        all_rows += rows
    return {'books': books, 'trades': sorted(all_rows, key=lambda r: r['sell_time'], reverse=True)}


def watchlist(root=DATA, strategies=None, days=7):
    """관심 종목 탭: 재진입 감시(급등주 v3), 최근 GPT가 거른 종목, 가장 최근 v3(장 마감 반전) 후보"""
    watches = []
    for b in list_books(strategies or live_strategies()):
        p = root / b['book'] / 'reentry.json'
        if p.exists():
            for w in json.loads(p.read_text(encoding='utf-8'))['watches']:
                watches.append({**w, 'label': b['label']})
    rejected = []
    for p in sorted((root / 'gpt').glob('*.jsonl'))[-days:]:
        for c in gpt_calls(p.stem, root):
            if c['error'] or not c['enter']:
                rejected.append({**c, 'day': p.stem})
    v3days = sorted(p.stem for p in (root / V3 / 'decisions').glob('*.csv'))
    return {'watches': watches, 'rejected': rejected[::-1],
            'cand_day': v3days[-1] if v3days else '', 'candidates': candidates(v3days[-1], root) if v3days else []}


def reports(root=DATA, strategies=None, doc=DOC):
    """운영 보고서 탭: 버전 표(docs/strategy_versions.md)에 장부별 진행(매도 건수·시작일), 관찰 일지, 백테스트 목록"""
    rows = []
    for line in doc.read_text(encoding='utf-8').splitlines() if doc.exists() else []:
        cells = [c.replace('**', '').strip() for c in line.strip().strip('|').split('|')]
        if len(cells) >= 7 and cells[2].startswith('`'):
            book = cells[2].strip('`')
            t = trades(book, root)
            rows.append({'strategy': cells[0], 'version': cells[1], 'book': book, 'account': cells[3],
                         'change': cells[4], 'start': cells[5], 'judge': cells[6],
                         'closed': int((t['side'] == 'SELL').sum()), 'first': t['day'].min() if len(t) else ''})
    journal, summary = RESULTS / 'journal.md', ROOT / 'docs' / 'backtest_summary.md'
    return {'versions': rows, 'journal': journal.read_text(encoding='utf-8') if journal.exists() else '',
            'backtests': [l[3:] for l in summary.read_text(encoding='utf-8').splitlines() if l.startswith('## ')]
            if summary.exists() else []}


def trade_bars(code, start, end, root=DATA):
    """산 날 ~ 판 날 분봉 (data/minute/YYYYMMDD/<code>.csv). 하루를 넘으면 5분봉으로 줄임. 없는 날은 missing에"""
    days = sorted(p.name for p in (root / 'minute').glob('2*') if p.is_dir() and start <= p.name <= end)
    out, missing = [], []
    for d in sorted(set(days) | {start, end}):
        b = bars(d, code, root)
        if b is None:
            missing.append(d)
            continue
        if start != end:
            b = b.assign(k=b['hhmm'].str[:3] + (b['hhmm'].str[3].astype(int) // 5 * 5).astype(str)) \
                 .groupby('k').agg(hhmm=('hhmm', 'first'), high=('high', 'max'), low=('low', 'min'), close=('close', 'last')).reset_index()
        out += [{'day': d, 'hhmm': r.hhmm, 'close': float(r.close), 'high': float(r.high), 'low': float(r.low)}
                for r in b.itertuples()]
    return {'bars': out, 'missing': missing}


TABS = {'/history': history, '/watch': watchlist, '/reports': reports}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        u = urlparse(self.path)
        if u.path == '/':
            self.send(200, PAGE.read_bytes(), 'text/html; charset=utf-8')
        elif u.path in TABS:
            self.send(200, json.dumps(TABS[u.path](), ensure_ascii=False, default=str).encode('utf-8'))
        elif u.path == '/bars':
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            code, start, end = q.get('code', ''), q.get('from', ''), q.get('to', '')
            if not (re.fullmatch(r'[0-9A-Z]{6}', code) and re.fullmatch(r'\d{8}', start) and re.fullmatch(r'\d{8}', end)):
                return self.send(400, b'{"error": "code=XXXXXX&from=YYYYMMDD&to=YYYYMMDD"}')
            self.send(200, json.dumps(trade_bars(code, start, end), ensure_ascii=False).encode('utf-8'))
        elif u.path == '/data':
            day = (parse_qs(u.query).get('day') or [None])[0]
            if day and not (day.isdigit() and len(day) == 8):
                return self.send(400, b'{"error": "day=YYYYMMDD"}')
            self.send(200, json.dumps(data(day), ensure_ascii=False).encode('utf-8'))
        else:
            self.send(404, b'{}')

    def send(self, status, body, kind='application/json; charset=utf-8'):
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


if __name__ == '__main__':
    port = int(sys.argv[1]) if len(sys.argv) > 1 else int(os.getenv('PERSONAL_PORT') or 8643)
    print(f'http://localhost:{port}')
    ThreadingHTTPServer(('127.0.0.1', port), Handler).serve_forever()
