"""개인 페이지: 내 장부들(모의·가상)의 성적, 그날 매매와 이유, v3 후보와 빠진 이유. 이 PC에서만 열린다

    python -m tools.personal           http://localhost:8643 을 연다 (팀 전광판 8642와 따로)

자료는 data/<장부>/의 trades.csv·state.json, v3 후보는 data/paper_close_reversal_v3/decisions/YYYYMMDD.csv.
장부 설명은 docs/strategy_versions.md 표의 '바꾼 것' 칸을 그대로 쓴다 (설명을 한 곳에서만 고치게).
평가액은 매입가 기준 (현금 + 보유 수량 × 매입가). 실시간 시세는 슬랙 잔고판에서 본다.
"""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import config                                        # noqa: E402
from tools.dashboard import trades                   # noqa: E402
from tools.team_export import books as list_books    # noqa: E402

DATA = ROOT / 'data'
DOC = ROOT / 'docs' / 'strategy_versions.md'
PAGE = Path(__file__).with_name('personal.html')
V3 = 'paper_close_reversal_v3'


def descriptions(doc=DOC):
    """{장부: 바꾼 것} docs 표의 `장부` 칸과 '바꾼 것' 칸"""
    out = {}
    for line in doc.read_text(encoding='utf-8').splitlines() if doc.exists() else []:
        cells = [c.strip() for c in line.strip().strip('|').split('|')]
        if len(cells) >= 5 and cells[2].startswith('`'):
            out[cells[2].strip('`')] = cells[4]
    return out


def book_data(book, label, account, capital, day, root=DATA, desc=''):
    t = trades(book, root)
    sells = t[t['side'] == 'SELL']
    profit = pd.to_numeric(sells['profit'], errors='coerce').fillna(0)
    path = root / book / 'state.json'
    state = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    cash = state.get('cash', capital)
    pos = [{'code': c, 'name': p.get('name', c), 'qty': p['qty'], 'avg_price': p['avg_price'],
            'since': p.get('time', '')} for c, p in state.get('positions', {}).items()]
    equity = cash + sum(p['qty'] * p['avg_price'] for p in pos)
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
                    'sector_view': a.get('sector_view', ''), 'error': r.get('error')})
    return out


def data(day=None, root=DATA, strategies=None, doc=DOC):
    bs = list_books(strategies or config.STRATEGIES)
    days = sorted({d for b in bs for d in trades(b['book'], root)['day']}
                  | {p.stem for p in (root / 'gpt').glob('*.jsonl')}, reverse=True)
    day = day or (days[0] if days else '')
    desc = descriptions(doc)
    return {'day': day, 'days': days, 'candidates': candidates(day, root), 'gpt': gpt_calls(day, root),
            'books': [book_data(b['book'], b['label'], b['account'], b['capital'], day, root,
                                desc.get(b['book'], '')) for b in bs]}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        u = urlparse(self.path)
        if u.path == '/':
            self.send(200, PAGE.read_bytes(), 'text/html; charset=utf-8')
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
