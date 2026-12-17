"""이 PC의 팀 전광판: claude.ai 팀 전광판과 같은 화면(artifact_page.html)·같은 계산, 이 PC에서만 열린다

    python -m tools.dashboard          http://localhost:8642 을 연다

자료는 tools/artifact_export.py가 만드는 data/artifact/ (여기 있는 계산 함수를 씀). 페이지를 열 때 그 자료가
FRESH초보다 오래됐으면 다시 만든다 (장 마감 뒤에는 팀원 종목 분봉을 받느라 한국투자 API를 조금 부름).
탭: 나(이 PC의 data/), 팀원(.env의 TEAM_DIR 공유 폴더, tools/team_export.py가 내보낸 것), 주간 랭킹(모의 장부만)
손익은 장부 기록 기준: 실현 손익 + 들고 있는 종목의 (그 분 종가 × 수량 - 매수 금액).
전날부터 들고 온 종목은 어제 종가 기준 (그날 하루 손익만, 12-16부터). 어제 분봉이 없으면 매입가 기준.
"""
import importlib
import json
import os
import re
import sys
import threading
import time
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv                       # noqa: E402

load_dotenv(ROOT / '.env', override=True)

import config                                        # noqa: E402
from tools.team_export import books as list_books    # noqa: E402
from trader.paper_broker import TRADE_FIELDS         # noqa: E402

DATA = Path(os.getenv('QT_DATA') or ROOT / 'data')     # tools/personal.py와 같은 환경 변수
INDEX = '069500'                                     # KODEX 200
TEAM = Path(os.getenv('TEAM_DIR', '').strip() or ROOT / 'no_team')   # 구글 드라이브 공유 폴더 (tools/team_export.py)
ME = os.getenv('TEAM_NAME', '').strip() or '나'


def source(person):
    """(자료 폴더, [(장부, 이름, 자금, 계좌)]). 나는 이 PC의 data/, 팀원은 공유 폴더의 그 사람 폴더"""
    if person in ('', ME):
        bs = list_books(importlib.reload(config).STRATEGIES)   # 서버를 며칠 켜 둬도 새로 넣은 장부가 보이게
        return DATA, [(b['book'], b['label'], b['capital'], b['account']) for b in bs]
    root = TEAM / person
    bs = json.loads((root / 'books.json').read_text(encoding='utf-8'))
    return root, [(b['book'], b['label'], b['capital'], b['account']) for b in bs]


def people():
    """공유 폴더에서 장부를 내보낸 사람들 (나 포함)"""
    return sorted(p.name for p in TEAM.iterdir() if (p / 'books.json').exists()) if TEAM.is_dir() else []


def bars(day, code, root=DATA):
    path = root / 'minute' / day / f'{code}.csv'
    if not path.exists():
        path = DATA / 'minute' / day / f'{code}.csv'      # 팀원이 안 보낸 분봉은 이 PC에 있으면 그것으로
    if not path.exists():
        return None
    b = pd.read_csv(path, dtype={'time': str})
    b['hhmm'] = b['time'].str[:4]
    return b


def trades(book, root=DATA):
    path = root / book / 'trades.csv'
    if not path.exists():                            # 아직 매매가 없는 장부 (팀원 모멘텀 장부 등)
        return pd.DataFrame(columns=TRADE_FIELDS + ['day', 'hhmm'])
    # 예전 장부는 머리줄에 version 칸이 없어서 칸 이름을 직접 준다
    t = pd.read_csv(path, dtype={'code': str}, names=TRADE_FIELDS, skiprows=1, encoding='utf-8-sig')
    t['day'] = t['time'].str[:10].str.replace('-', '')
    t['hhmm'] = t['time'].str[11:16].str.replace(':', '')
    return t


def held_at_open(t, day):
    """{code: (수량, 매수 금액, 종목명)} 그날 시작할 때 들고 있던 종목"""
    held = {}
    for r in t[t['day'] < day].itertuples():
        if r.side == 'BUY':
            held[r.code] = (r.qty, r.amount + r.fee, getattr(r, 'name', r.code))
        else:
            held.pop(r.code, None)
    return held


def prev_close(code, day, root=DATA):
    """day 전 가장 최근 저장된 분봉의 마지막 종가. 없으면 None"""
    for d in sorted({p.name for r in (root, DATA) for p in (r / 'minute').glob('2*') if p.name < day}, reverse=True)[:10]:
        b = bars(d, code, root)
        if b is not None and len(b):
            return float(b['close'].iloc[-1])
    return None


def day_pnl(t, day, closes, base=None):
    """[(hhmm, 손익 원)] 분마다. t: 장부 매매 기록, closes: {code: Series(hhmm → 종가)}
    base: {code: 어제 종가} 전날부터 들고 온 종목은 이 값 기준 (없는 종목은 매입가 기준)"""
    held, shift = {}, {}
    for c, (qty, cost, _) in held_at_open(t, day).items():
        b = (base or {}).get(c)
        held[c] = (qty, qty * b if b else cost)
        shift[c] = cost - held[c][1]                    # 매도 손익(매입가 기준)을 어제 종가 기준으로 바꿀 몫
    today = t[t['day'] == day]
    minutes = sorted({m for c in closes.values() for m in c.index}) or sorted(set(today['hhmm']))  # 분봉 없는 날은 매매 시각만
    out, realized, i, rows = [], 0.0, 0, list(today.itertuples())
    for m in minutes:
        while i < len(rows) and rows[i].hhmm <= m:
            r = rows[i]
            if r.side == 'BUY':
                held[r.code] = (r.qty, r.amount + r.fee)
            else:
                held.pop(r.code, None)
                realized += float(r.profit) + shift.pop(r.code, 0.0)
            i += 1
        value = 0.0
        for code, (qty, cost) in held.items():
            c = closes.get(code)
            px = c[c.index <= m] if c is not None else None
            value += qty * px.iloc[-1] - cost if px is not None and len(px) else 0.0   # 시세 없으면 매입가로
        out.append((m, round(realized + value)))
    return out


def day_data(day, person=''):
    out = {'books': [], 'trades': [], 'stocks': {}, 'held': {}, 'v3': [], 'report': []}
    root, bs = source(person)
    logs = [(b, label, cap, trades(b, root)) for b, label, cap, _ in bs]
    codes = {INDEX} | {c for *_, t in logs for c in t.loc[t['day'] <= day, 'code']}
    closes = {}
    for c in codes:
        b = bars(day, c, root)
        if b is not None:
            closes[c] = b.set_index('hhmm')['close']
    for b, label, cap, t in logs:
        base = {c: prev_close(c, day, root) for c in held_at_open(t, day)}
        curve = day_pnl(t, day, closes, base)
        out['books'].append({'label': label, 'curve': [(m, v / cap * 100) for m, v in curve],
                             'pnl': curve[-1][1] if curve else 0})
        for r in t[t['day'] == day].itertuples():
            out['trades'].append({'book': label, 'side': r.side, 'code': r.code, 'name': r.name, 'hhmm': r.hhmm,
                                  'qty': int(r.qty), 'price': float(r.price),
                                  'profit': None if pd.isna(r.profit) else float(r.profit)})
            out['stocks'][r.code] = r.name
        for code, (_, _, name) in held_at_open(t, day).items():     # 며칠씩 들고 가는 장부는 매매 없는 날도 차트를 보게
            out['held'][code] = name
            out['stocks'].setdefault(code, name)
    if INDEX in closes:
        k = closes[INDEX]
        out['index'] = [(m, (v / k.iloc[0] - 1) * 100) for m, v in k.items()]
    try:                                             # v3 판단: 내 것은 이 PC에서 계산, 팀원 것은 공유 폴더의 v3/<날짜>.csv
        table = None
        if root == DATA:
            from tools import v3_report
            res = v3_report.analyze(day)
            if res is not None:
                d = pd.read_csv(DATA / 'paper_close_reversal_v3' / 'decisions' / f'{day}.csv', dtype={'code': str})
                peers = d.groupby('code')['peers'].last().fillna('')
                table = res[0].assign(peers=lambda x: x['code'].map(peers))
        elif (root / 'v3' / f'{day}.csv').exists():
            table = pd.read_csv(root / 'v3' / f'{day}.csv', dtype={'code': str, 'peers': str}).fillna({'peers': ''})
        if table is not None:
            table = table.astype(object)
            out['v3'] = table.where(table.notna(), None).to_dict('records')
            for r in out['v3']:
                out['stocks'].setdefault(r['code'], r['name'])
            from trader import basket
            b = basket.load(day)
            out['names'] = {} if b is None else dict(zip(b['code'], b['name']))    # 업종 동료 이름
    except Exception as ex:                          # v3 기록이 없거나 깨진 날도 나머지는 보이게
        out['v3_error'] = str(ex)
    path = DATA / 'paper_close_reversal_v3' / 'report.csv' if root == DATA else root / 'v3_effect.csv'
    if path.exists():
        r = pd.read_csv(path, dtype={'day': str})[['day', 'filter_effect', 'range_effect']].astype(object)
        out['report'] = r.where(r.notna(), None).to_dict('records')       # NaN은 JSON에 못 넣음
    return out


def days_of(person=''):
    """그 사람의 분봉이나 매매가 있는 날 (최근 날짜부터)"""
    root, bs = source(person)
    days = {p.name for p in (root / 'minute').iterdir() if p.name.isdigit()} if (root / 'minute').is_dir() else set()
    for b, *_ in bs:
        days |= set(trades(b, root)['day'].dropna())
        if (root / b / 'equity.csv').exists():          # 매매 없는 날도 장 마감 총자산이 있으면 탭에 보이게
            days |= set(pd.read_csv(root / b / 'equity.csv', dtype={'day': str})['day'])
    return sorted(days, reverse=True)


def monday(day):
    d = datetime.strptime(day, '%Y%m%d')
    return (d - timedelta(days=d.weekday())).strftime('%Y%m%d')


def week_rows(entries, week=None):
    """entries: [(사람, 장부 이름, 자금, 총자산 표(day, equity), 매매 기록)]. 그 주(월요일 YYYYMMDD) 순위
    주간 수익률 = 그 주 마지막 날 총자산 ÷ 지난주 마지막 날 총자산 - 1 (지난주 기록이 없으면 자금 기준)"""
    weeks = sorted({monday(d) for *_, eq, _ in entries for d in eq['day']}, reverse=True)
    if not weeks:
        return {'weeks': [], 'week': None, 'rows': []}
    week = week if week in weeks else weeks[0]
    end = (datetime.strptime(week, '%Y%m%d') + timedelta(days=7)).strftime('%Y%m%d')
    rows = []
    for person, label, cap, eq, t in entries:
        now = eq[(eq['day'] >= week) & (eq['day'] < end)]
        if now.empty:
            continue
        before = eq[eq['day'] < week]
        base = float(before['equity'].iloc[-1]) if len(before) else float(cap)
        sells = pd.to_numeric(t.loc[(t['side'] == 'SELL') & (t['day'] >= week) & (t['day'] < end), 'profit'])
        last = float(now['equity'].iloc[-1])
        rows.append({'person': person, 'label': label, 'ret': (last / base - 1) * 100, 'pnl': last - base,
                     'sells': len(sells), 'win': float((sells > 0).mean()) * 100 if len(sells) else None,
                     'worst': float(sells.min()) if len(sells) else None,
                     'curve': [(d, (e / base - 1) * 100) for d, e in zip(now['day'], now['equity'])]})
    rows.sort(key=lambda r: -r['ret'])
    return {'weeks': weeks, 'week': week, 'rows': rows}


def merge_mock(parts):
    """[(이름, 자금, 총자산 표, 매매 기록)] 한 모의 계좌를 나눠 쓰는 장부들 → 한 줄 (같은 돈이라 자금은 한 번만)
    총자산 = 자금 + 장부마다 (그날 총자산 - 그 장부 자금). 아직 기록이 없는 날의 장부는 손익 0"""
    if len(parts) <= 1:
        return parts
    cap = max(c for _, c, _, _ in parts)
    days = sorted({d for *_, eq, _ in parts for d in eq['day']})
    total = cap + sum(eq.set_index('day')['equity'].reindex(days).ffill().fillna(c) - c for _, c, eq, _ in parts)
    return [(' + '.join(n for n, *_ in parts), cap, pd.DataFrame({'day': days, 'equity': total.values}),
             pd.concat([t for *_, t in parts], ignore_index=True))]


def mock_books(person):
    """[(이름, 자금, 총자산 표, 매매 기록)] 그 사람의 모의 장부. 한 사람 = 모의 계좌 하나라서 여러 개면 합친다"""
    root, parts = TEAM / person, []
    for b in json.loads((root / 'books.json').read_text(encoding='utf-8')):
        path = root / b['book'] / 'equity.csv'
        if b['account'] == 'mock' and path.exists():
            parts.append((b['label'], b['capital'], pd.read_csv(path, dtype={'day': str}), trades(b['book'], root)))
    return merge_mock(parts)


def ranking(week=None):
    """주간 랭킹: 공유 폴더의 모든 사람(나 포함)의 모의 계좌, 사람마다 한 줄"""
    # 내 것도 공유 폴더에 내보낸 기록으로 (팀원과 같은 기준)
    return week_rows([(person, *x) for person in people() for x in mock_books(person)], week)


# 팀 전광판(claude.ai 아티팩트)을 이 PC에서: 같은 화면(artifact_page.html)에 같은 자료(data/artifact), 저장은 이 PC 파일에
TOOLS = Path(__file__).parent
STORE = DATA / 'team_store.json'                     # {모음 경로: {문서: 내용}}
FRESH = 300                                          # 초
_export_lock = threading.Lock()


def refresh_data():
    """화면 자료(data/artifact)가 FRESH초보다 오래됐으면 다시 만든다. 동시에 여러 번 열어도 한 번만"""
    mark = DATA / 'artifact' / 'daily.csv'
    with _export_lock:
        if mark.exists() and time.time() - mark.stat().st_mtime < FRESH:
            return
        from tools import artifact_export
        artifact_export.run(log=lambda *_: None)
STORE_PATH = re.compile(r'^(data/team/(bubbles|reactions|strategy)|data/users/local/watch/people)/[A-Za-z0-9_\-.~:@+]{1,200}$')


def team_page():
    """artifact_page.html의 스크립트는 저마다 따로 실행되게 감싸서(대시보드 형식처럼) 로컬 틀에 끼운다"""
    page = (TOOLS / 'artifact_page.html').read_text(encoding='utf-8')
    page = page.replace('<script>', '<script>(() => {').replace('</script>', '})();</script>')
    return (TOOLS / 'team_local.html').read_text(encoding='utf-8').replace('<!--PAGE-->', page).encode('utf-8')


def team_data(name):
    """화면이 읽는 자료 하나: 전략 요약은 json, 나머지는 artifact_export가 만든 csv (빈 칸은 null, 숫자도 글자로)"""
    if name == 'strategy':
        return json.loads((TOOLS / 'strategy_meta.json').read_text(encoding='utf-8'))
    path = DATA / 'artifact' / f'{name}.csv'
    if not re.fullmatch(r'[a-z_0-9]+', name) or not path.exists():
        return None
    t = pd.read_csv(path, dtype=str, keep_default_na=False)
    return [{k: (v if v != '' else None) for k, v in r.items()} for r in t.to_dict('records')]


def store_rows(path, store=None):
    store = store or STORE
    s = json.loads(store.read_text(encoding='utf-8')) if store.exists() else {}
    return [{**v, 'id': k} for k, v in s.get(path, {}).items()]


def store_set(doc, data, store=None):
    store = store or STORE                           # tools/personal_api.py(VM)는 쓰기 되는 자기 data/에
    s = json.loads(store.read_text(encoding='utf-8')) if store.exists() else {}
    path, name = doc.rsplit('/', 1)
    s.setdefault(path, {})[name] = data
    store.write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding='utf-8')


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        if urlparse(self.path).path != '/team/store':
            return self.send(404, {'error': '없는 주소'})
        n = int(self.headers.get('Content-Length') or 0)
        if not 0 < n <= 10_000:
            return self.send(400, {'error': '내용이 없거나 너무 큼'})
        try:
            body = json.loads(self.rfile.read(n))
            doc, data = body['path'], body['data']
        except (ValueError, KeyError, TypeError):
            return self.send(400, {'error': '형식이 다름'})
        if not isinstance(doc, str) or not STORE_PATH.match(doc) or not isinstance(data, dict):
            return self.send(400, {'error': '저장할 수 없는 경로'})
        store_set(doc, data)
        self.send(200, {'ok': True})

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path in ('/', '/team'):
            try:
                refresh_data()
            except Exception as ex:                  # 못 만들어도 지난 자료로 연다
                print('전광판 자료 다시 만들기 실패 :', ex)
            return self.send(200, team_page(), 'text/html; charset=utf-8')
        if u.path.startswith('/team/data/'):
            rows = team_data(u.path.rsplit('/', 1)[1])
            return self.send(404, {'error': '없는 자료'}) if rows is None else self.send(200, rows)
        if u.path == '/team/store':
            return self.send(200, store_rows(q.get('path', '')))
        if re.fullmatch(r'/_blob/[0-9a-f]{32}', u.path):            # 프로필 사진 (아티팩트에 올린 것과 같은 이름)
            f = DATA / 'artifact' / 'blobs' / f'{u.path[7:]}.webp'
            return self.send(200, f.read_bytes(), 'image/webp') if f.exists() else self.send(404, {'error': '없는 사진'})
        self.send(404, {'error': '없는 주소'})

    def send(self, status, body, kind='application/json; charset=utf-8'):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False, default=float).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):                    # 요청마다 화면에 찍지 않는다
        pass


if __name__ == '__main__':
    port = int(sys.argv[1]) if len(sys.argv) > 1 else int(os.getenv('DASHBOARD_PORT') or 8642)   # 8000은 다른 개발 서버와 겹쳐서
    print(f'http://localhost:{port} (끝내려면 Ctrl+C)')
    ThreadingHTTPServer(('127.0.0.1', port), Handler).serve_forever()
