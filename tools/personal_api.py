"""개인 페이지 FastAPI 판 (서버 공부 1·2블록, docs/server_plan.md). 화면·자료 함수는 tools/personal.py 것을 그대로 쓴다

    python -m tools.personal_api            http://localhost:8000
    uvicorn tools.personal_api:app --reload --port 8000   (코드를 고치면 저절로 다시 켜짐)
    pythonw.exe로 켜면 uvicorn 로그를 쓸 곳이 없어 바로 꺼진다. 창 없이 돌리려면 python.exe를 숨김 창으로 (Start-Process -WindowStyle Hidden)

기존 서버(python -m tools.personal, 8643)는 그대로 둔다 (로그인 없음, 이 PC에서만).

로그인 (2블록, tools/auth.py): /login·/forgot·/reset 말고는 모두 로그인해야 열린다. 계정은 python -m tools.add_user add 이메일
비밀번호 찾기: /forgot에서 이메일을 넣으면 재설정 링크(30분, 한 번만)를
    .env에 SMTP_HOST·SMTP_PORT·SMTP_USER·SMTP_PASSWORD·SMTP_FROM이 있으면 메일로 보내고,
    없으면 이 서버 창(로그)에만 찍는다 → 관리자가 직접 전해 준다. python -m tools.add_user reset 이메일 로도 만든다
역할 (6블록): owner는 모든 주소, team은 팀 전광판(/team, /team/*, /_blob/*)과 /me·/logout만. 나머지는 403
팀 전광판은 tools/dashboard.py와 같은 화면·자료(data/artifact, 윈도우에서 만든 것)를 읽기만 한다. 말풍선·리액션 저장은 이 서버의 data/team_store.json
.env의 BASE_URL(예: https://xxx.ts.net)이 링크 앞부분, 없으면 요청 받은 주소. AUTH_SECURE_COOKIE=1이면 쿠키를 HTTPS 전용으로 (5블록)
"""
import asyncio
import base64
import hashlib
import html
import json
import logging
import os
import re
import secrets
import smtplib
import threading
import time
from datetime import datetime, timedelta
from email.message import EmailMessage
from urllib.parse import parse_qs, quote

from dotenv import load_dotenv
from fastapi import FastAPI, Path, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response

from tools import auth, dashboard, personal

load_dotenv(personal.ROOT / '.env')
log = logging.getLogger('uvicorn.error')
app = FastAPI(title='내 장부', docs_url='/docs')     # /docs 에서 주소 목록과 시험 화면을 볼 수 있다 (로그인 뒤)

DAY = r'^\d{8}$'
CODE = r'^[0-9A-Z]{6}$'
COOKIE = 'session'
PUBLIC = {'/login', '/forgot', '/reset'}            # 로그인 없이 여는 주소. 나머지(/docs, /openapi.json 포함)는 모두 막힘
TEAM_OK = re.compile(r'^/(team(/[a-z_0-9]+)*|_blob/[0-9a-f]{32}|me|logout)$')   # team 역할이 여는 주소 (나머지는 막는 쪽이 기본)
PRIVATE = {'whatif'}                                # 본인 것만: /team/data로는 안 주고 /team/mine에서 걸러 줌
MEMO_MAX = 200
REVIEWS = personal.ROOT / 'data' / 'reviews'        # GPT 주간 복기 (tools/gpt_review.py가 사람마다 data/reviews/<uid>/<주>.json)
TEAM_STORE = personal.ROOT / 'data' / 'team_store.json'    # VM에서도 쓰기 되는 곳 (QT_DATA 공유 폴더는 읽기 전용)
# 저장 경로: 팀 공용(말풍선·리액션·전략 설명)과 사람마다 찜 목록 (u + 이메일 해시, 이메일 자체는 화면에 안 나가게)
STORE_PATH = re.compile(r'^(data/team/(bubbles|reactions|strategy)|data/users/u[0-9a-f]{16}/(watch/people|memos))/[A-Za-z0-9_\-.~:@+]{1,200}$')
_store_lock = threading.Lock()
FEEDBACK = personal.ROOT / 'data' / 'feedback.json'    # 의견 보내기: [{id, at, uid, person, email, text, status, reply}]
FB_MAX = 1000
FB_PER_DAY = 20                                      # 한 사람 하루 (파일이 끝없이 커지지 않게)


@app.middleware('http')
async def require_login(request: Request, call_next):
    """모든 요청을 한 곳에서 검사 (주소마다 붙이다 빠뜨리는 일이 없게)"""
    if request.url.path not in PUBLIC:
        s = auth.session(request.cookies.get(COOKIE))
        if not s:
            if request.method == 'GET' and request.url.path in ('/', '/team'):
                return RedirectResponse('/login', 303)
            return JSONResponse({'error': '로그인이 필요합니다'}, 401)
        request.state.user, request.state.role, request.state.person = s
        if s[1] != 'owner' and not TEAM_OK.match(request.url.path):
            if request.method == 'GET' and request.url.path == '/':
                return RedirectResponse('/team', 303)
            return JSONResponse({'error': '볼 수 없는 화면입니다'}, 403)
    return await call_next(request)


# ------------------------------------------------------------ 자료 (1블록)
def as_json(obj):
    """자료 함수 결과를 JSON으로. 기존 서버처럼 json.dumps를 쓴다 (날짜·NaN 같은 값도 default=str로 글자로)"""
    return Response(json.dumps(obj, ensure_ascii=False, default=str), media_type='application/json; charset=utf-8')


@app.get('/', include_in_schema=False)
def page(request: Request):
    html_ = personal.PAGE.read_text(encoding='utf-8')
    return HTMLResponse(html_.replace('<body>', '<body>' + topbar(request.state, '/'), 1))


@app.get('/data')
def data(day: str | None = Query(None, pattern=DAY, description='YYYYMMDD, 비우면 가장 최근 날')):
    """그날 장부별 성적·매매, v3 후보"""
    return as_json(personal.data(day))


@app.get('/history')
def history():
    """매수·매도를 짝지은 거래 내역과 장부별 통계"""
    return as_json(personal.history())


@app.get('/watch')
def watch():
    """관심 종목"""
    return as_json(personal.watchlist())


@app.get('/reports')
def reports():
    """운영 보고서 (버전 표, 주간 일지)"""
    return as_json(personal.reports())


@app.get('/bars')
def bars(code: str = Query(..., pattern=CODE), start: str = Query(..., alias='from', pattern=DAY),
         end: str = Query(..., alias='to', pattern=DAY)):
    """거래 차트용 분봉: 산 날 ~ 판 날"""
    return as_json(personal.trade_bars(code, start, end))


@app.get('/me')
def me(request: Request):
    """로그인한 이메일 (화면 위쪽 표시용)"""
    return {'email': request.state.user}


# ------------------------------------------------------------ 팀 전광판 (6블록)
FB_STATUS = {'new': '새 의견', 'doing': '보는 중', 'done': '반영함'}    # feedback_form.html의 ST와 같게
FB_FORM = (personal.ROOT / 'tools' / 'feedback_form.html').read_text(encoding='utf-8').replace('__FBMAX__', str(FB_MAX))

RAIL = (personal.ROOT / 'tools' / 'side_rail.html').read_text(encoding='utf-8')
ICONS = {  # side_rail.html (#040)과 같은 선 아이콘
    '/team': '<path d="M4 11l8-6.5 8 6.5V19a1 1 0 0 1-1 1h-4.5v-5h-5v5H5a1 1 0 0 1-1-1z"/>',
    '/team#mine': '<path d="M4 19.5h16M6.5 16l4-5 3.5 3 4.5-6.5"/>',
    '/': '<path d="M6 4.5h10.5a1.5 1.5 0 0 1 1.5 1.5v13.5H7.5A1.5 1.5 0 0 1 6 18zM6 18a1.5 1.5 0 0 1 1.5-1.5H18M9.5 8.5h5"/>',
    '/admin': '<path d="M5 19.5V13M5 9V4.5M12 19.5V11M12 7V4.5M19 19.5V15M19 11V4.5M3 13h4M10 7h4M17 15h4"/>',
}


def topbar(state, here):
    """모든 화면 왼쪽의 같은 메뉴 레일: 팀 전광판 · 내 복기 · 내 장부·관리(주인만) · 의견 보내기 · 로그아웃. here는 지금 주소"""
    links = [('/team', '팀 전광판'), ('/team#mine', '내 복기')]
    owner = state.role == 'owner'
    if owner:
        links += [('/', '내 장부'), ('/admin', '관리')]
    new = sum(f.get('status') == 'new' for f in fb_rows()) if owner else 0
    items = ''.join(
        f'<li><a class="u040-it" href="{u}" style="--i:{i}"{" aria-current=page" if u == here else ""}>'
        f'<svg viewBox="0 0 24 24" aria-hidden="true">{ICONS[u]}</svg><span>{t}</span>'
        + (f'<em class="u040-bd" aria-label="새 의견 {new}개">{new}</em>' if u == '/admin' and new else '') + '</a></li>'
        for i, (u, t) in enumerate(links))
    name = state.person or (state.user or '').split('@')[0]
    return (RAIL.replace('__ITEMS__', items).replace('__I1__', str(len(links))).replace('__I2__', str(len(links) + 1))
            .replace('__NAME__', html.escape(name)).replace('__ROLE__', '주인' if owner else '팀원') + FB_FORM)


def uid(email):
    return 'u' + hashlib.sha256(email.encode('utf-8')).hexdigest()[:16]


def pid(name):
    """artifact_page.html의 pid()와 같은 문서 이름 ('p-' + UTF-8 base64, / → _, = 뗌)"""
    return 'p-' + base64.b64encode(name.encode('utf-8')).decode('ascii').replace('/', '_').rstrip('=')


def may_write(doc, data, state):
    """리액션은 누구나, 찜은 자기 목록만, 말풍선은 자기 이름 것만, 전략 설명은 자기 것만 (owner는 전략 설명만 모두)"""
    kind, name = doc.rsplit('/', 1)
    if kind == 'data/team/reactions':
        return True
    if kind.startswith('data/users/'):
        mine = f'data/users/{uid(state.user)}/'
        if kind == mine + 'memos':                   # 매매 메모: 한 줄, 자기 목록에만
            return isinstance(data.get('text'), str) and len(data['text']) <= MEMO_MAX and isinstance(data.get('key'), str)
        return kind == mine + 'watch/people'
    if state.role == 'owner' and kind != 'data/team/bubbles':
        return True
    me = state.person
    if not me or data.get('person') != me:
        return False
    return name == pid(me) or (kind == 'data/team/strategy' and bool(data.get('book')) and name == pid(f"{me}|{data['book']}"))


@app.get('/team', include_in_schema=False)
def team(request: Request):
    """tools/dashboard.py와 같은 화면. 자료를 다시 만들지는 않는다 (VM에는 키도 쓰기 권한도 없음)"""
    page = dashboard.team_page().decode('utf-8')
    st = request.state
    page = re.sub(r'<p class="local-note">.*?</p>', lambda _: topbar(st, '/team'), page, count=1, flags=re.S)
    me = json.dumps({'id': uid(st.user), 'person': st.person, 'owner': st.role == 'owner',
                     'gpt': bool(os.getenv('OPENAI_API_KEY', '').strip())}, ensure_ascii=False)   # 키를 빼면 GPT 칸이 '꺼짐'으로
    me = me.replace('<', r'\u003c')                 # 이름에 </script>가 있어도 스크립트를 못 끊게
    # 화면이 누구인지 알게 (team_local.html의 흉내 스크립트보다 먼저 실행)
    return HTMLResponse(page.replace('<head>', f'<head><script>window.QT_USER = {me};</script>', 1))


_team_json = {}     # name → (파일 시각, JSON): pnl·bars가 합쳐 JSON 24MB라 열 때마다 새로 만들면 e2-micro에서 몇 초


@app.get('/team/data/{name}')
def team_data(request: Request, name: str):
    """전광판 자료 하나 (data/artifact의 csv, strategy는 전략 요약). 파일이 그대로면 만든 JSON을 다시 쓰고, 브라우저에 있으면 304"""
    if name in PRIVATE:
        return JSONResponse({'error': '없는 자료'}, 404)
    path = dashboard.DATA / 'artifact' / f'{name}.csv'
    stamp = path.stat().st_mtime_ns if path.exists() else 0     # strategy(json)는 배포 때 서버를 다시 켜니 0으로 충분
    if _team_json.get(name, (None,))[0] != stamp:
        rows = dashboard.team_data(name)
        if rows is None:
            return JSONResponse({'error': '없는 자료'}, 404)
        _team_json[name] = (stamp, json.dumps(rows, ensure_ascii=False, default=str).encode('utf-8'))
    etag = f'"{name}-{stamp}"'
    head = {'ETag': etag, 'Cache-Control': 'no-cache'}           # no-cache = 매번 물어보되 같으면 다시 안 받음
    if request.headers.get('if-none-match', '').removeprefix('W/') == etag:   # nginx gzip이 W/를 붙임
        return Response(status_code=304, headers=head)
    return Response(_team_json[name][1], media_type='application/json; charset=utf-8', headers=head)


@app.get('/team/mine/{name}')
def team_mine(request: Request, name: str):
    """본인 것만 보는 자료 (만약에 계산, GPT 주간 복기). 전광판 이름이 없는 계정은 빈 목록"""
    if name in ('review', 'explain'):                # 주간 복기 / 거래별 이유 찾기 (gpt_review.py가 만든 것)
        base = REVIEWS / uid(request.state.user)
        return as_json([json.loads(f.read_text(encoding='utf-8'))
                        for f in sorted((base / 'explain' if name == 'explain' else base).glob('*.json'))])
    if name == 'bars':                               # 내 거래 차트: 남의 거래 key면 404
        from tools import gpt_review
        r = gpt_review.my_trade(request.state.person, request.query_params.get('key', ''))
        if not r:
            return JSONResponse({'error': '내 거래가 아닙니다'}, 404)
        return as_json(personal.trade_bars(r['code'], r['buy_day'], r['sell_day']))
    rows = dashboard.team_data(name) if name in PRIVATE else None
    if rows is None:
        return JSONResponse({'error': '없는 자료'}, 404)
    me = request.state.person
    return as_json([r for r in rows if me and r.get('person') == me])


@app.post('/team/mine/explain')
async def team_explain(request: Request):
    """거래 한 건 GPT 설명 만들기 (본인 거래만, 하루 상한). 한 번 만든 건 저장해 두고 다시 묻지 않음"""
    from tools import gpt_review
    if request.headers.get('content-type', '').split(';')[0] != 'application/json':
        return JSONResponse({'error': 'JSON만 받습니다'}, 415)
    try:
        key = json.loads(await request.body())['key']
    except (ValueError, KeyError, TypeError):
        return JSONResponse({'error': '형식이 다름'}, 400)
    if not isinstance(key, str) or not 0 < len(key) <= 200:
        return JSONResponse({'error': '형식이 다름'}, 400)
    st = request.state
    try:                                             # GPT 기다리는 동안 다른 요청을 막지 않게 스레드에서
        res = await asyncio.to_thread(gpt_review.explain, st.user, st.role, st.person, key, log=log.info)
    except LookupError as ex:
        return JSONResponse({'error': str(ex)}, 404)
    except gpt_review.gpt.GPTError as ex:
        return JSONResponse({'error': str(ex)}, 429 if '까지' in str(ex) or '상한' in str(ex) else 502)
    return as_json(res)


@app.get('/team/store')
def team_store(request: Request, path: str = ''):
    """말풍선·리액션·찜·전략 설명 (찜은 자기 것만)"""
    mine = f'data/users/{uid(request.state.user)}/'
    if path.startswith('data/users/') and path not in (mine + 'watch/people', mine + 'memos'):
        return JSONResponse({'error': '다른 사람의 찜·메모'}, 403)
    return as_json(dashboard.store_rows(path, TEAM_STORE))


@app.post('/team/store')
async def team_store_set(request: Request):
    if request.headers.get('content-type', '').split(';')[0] != 'application/json':
        return JSONResponse({'error': 'JSON만 받습니다'}, 415)
    raw = await request.body()
    if not 0 < len(raw) <= 10_000:
        return JSONResponse({'error': '내용이 없거나 너무 큼'}, 400)
    try:
        body = json.loads(raw)
        doc, data = body['path'], body['data']
    except (ValueError, KeyError, TypeError):
        return JSONResponse({'error': '형식이 다름'}, 400)
    if not isinstance(doc, str) or not STORE_PATH.match(doc) or not isinstance(data, dict):
        return JSONResponse({'error': '저장할 수 없는 경로'}, 400)
    if not may_write(doc, data, request.state):
        return JSONResponse({'error': '다른 사람 것은 고칠 수 없습니다'}, 403)
    with _store_lock:                                # 읽고-고쳐-쓰기라 동시에 두 번 오면 하나가 사라질 수 있어서
        TEAM_STORE.parent.mkdir(parents=True, exist_ok=True)
        dashboard.store_set(doc, data, TEAM_STORE)
    return {'ok': True}


# ------------------------------------------------------------ 의견 보내기 · 관리 (주인만)
def fb_rows():
    return json.loads(FEEDBACK.read_text(encoding='utf-8')) if FEEDBACK.exists() else []


def fb_save(rows):
    FEEDBACK.parent.mkdir(parents=True, exist_ok=True)
    tmp = FEEDBACK.with_suffix('.tmp')               # 쓰다 꺼져도 예전 파일은 남게
    tmp.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding='utf-8')
    tmp.replace(FEEDBACK)


async def json_body(request, limit=5000):
    """JSON 객체 하나 (아니면 None)"""
    if request.headers.get('content-type', '').split(';')[0] != 'application/json':
        return None
    raw = await request.body()
    try:
        body = json.loads(raw) if 0 < len(raw) <= limit else None
    except ValueError:
        return None
    return body if isinstance(body, dict) else None


@app.get('/team/feedback')
def feedback_mine(request: Request):
    """내가 보낸 의견과 답장 (최근 것부터)"""
    me = uid(request.state.user)
    keep = ('id', 'at', 'text', 'status', 'reply')
    return as_json([{k: f.get(k) for k in keep} for f in reversed(fb_rows()) if f['uid'] == me])


@app.post('/team/feedback')
async def feedback_send(request: Request):
    body = await json_body(request)
    text = (body or {}).get('text')
    if not isinstance(text, str) or not 0 < len(text.strip()) <= FB_MAX:
        return JSONResponse({'error': f'1~{FB_MAX}자로 써 주세요'}, 400)
    st, now = request.state, datetime.now()
    with _store_lock:
        rows = fb_rows()
        today = now.strftime('%Y-%m-%d')
        if sum(f['uid'] == uid(st.user) and f['at'].startswith(today) for f in rows) >= FB_PER_DAY:
            return JSONResponse({'error': f'하루 {FB_PER_DAY}번까지입니다'}, 429)
        rows.append({'id': secrets.token_hex(6), 'at': now.strftime('%Y-%m-%d %H:%M'), 'uid': uid(st.user),
                     'person': st.person, 'email': st.user, 'text': text.strip(), 'status': 'new', 'reply': ''})
        fb_save(rows)
    log.info('의견 받음 %s', st.person or uid(st.user))
    return {'ok': True}


@app.post('/admin/feedback')
async def feedback_answer(request: Request):
    """상태·답장 바꾸기 (주인만: /admin은 미들웨어가 team 역할을 막음)"""
    body = await json_body(request) or {}
    fid, status, reply = body.get('id'), body.get('status'), body.get('reply', '')
    if status not in FB_STATUS or not isinstance(reply, str) or len(reply) > FB_MAX:
        return JSONResponse({'error': '형식이 다름'}, 400)
    with _store_lock:
        rows = fb_rows()
        f = next((f for f in rows if f['id'] == fid), None)
        if not f:
            return JSONResponse({'error': '없는 의견'}, 404)
        f['status'], f['reply'] = status, reply.strip()
        fb_save(rows)
    return {'ok': True}


def gpt_usage(days=7):
    """[(날짜, {tag: 횟수}, 토큰 합)] 최근 days일 (gpt_review가 쓰는 data/reviews/gpt_log)"""
    out, base = [], REVIEWS / 'gpt_log'
    for i in range(days):
        day = datetime.now() - timedelta(days=i)
        p = base / f'{day:%Y%m%d}.jsonl'
        tags, tokens = {}, 0
        for line in (p.read_text(encoding='utf-8').splitlines() if p.exists() else []):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            tags[r.get('tag')] = tags.get(r.get('tag'), 0) + 1
            tokens += (r.get('usage') or {}).get('total_tokens') or 0
        out.append((f'{day:%m-%d}', tags, tokens))
    return out


def ago(ts):
    m = int((time.time() - ts) // 60)
    return f'{m}분 전' if m < 60 else f'{m // 60}시간 전' if m < 48 * 60 else f'{m // 1440}일 전'


ADMIN_CSS = ('body{margin:0;padding:16px;font:14px/1.5 "Pretendard Variable",Pretendard,-apple-system,BlinkMacSystemFont,system-ui,"Apple SD Gothic Neo","Malgun Gothic",sans-serif;background:#EEF5F2;color:#131B2B}'
             'main{max-width:1280px;margin:0 auto;background:#EEF5F2;border-radius:24px;padding:20px;box-shadow:0 24px 60px -36px rgba(47,74,99,.35)}'
             'section{background:#fff;border-radius:16px;padding:16px 18px;margin:0 0 14px}'
             'h1{font-size:24px;font-weight:750;letter-spacing:-.035em;margin:4px 0 14px}h2{font-size:16px;margin:0 0 10px}p.note{color:#56687A;font-size:13px;margin:0 0 8px}'
             'table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:6px 8px;border-top:1px solid #D8E5E0;vertical-align:top}'
             'th{font-weight:600;color:#56687A;font-size:12px}td.txt{white-space:pre-wrap;max-width:420px}'
             'textarea{width:100%;box-sizing:border-box;min-height:44px;font:inherit;border:1px solid #c7c7cc;border-radius:6px;padding:4px 6px;background:transparent;color:inherit}'
             'select,td button{font:inherit;padding:3px 8px;border-radius:6px;border:1px solid #c7c7cc;background:none;color:inherit}'
             '.old{color:#c9302c;font-weight:600}.wrap{overflow-x:auto}th{white-space:nowrap}'
             # 폰: 의견 표는 줄마다 카드처럼 세로로 쌓음
             '@media (max-width:640px){table.fb tr:first-child{display:none}table.fb tr,table.fb td{display:block}'
             'table.fb tr{border-top:1px solid #D8E5E0;padding:8px 0}table.fb td{border:0;padding:3px 0;max-width:none}}'
             'td button{background:#CFEAE0;color:#131B2B;border-color:transparent;font-weight:600;white-space:nowrap}'
             '@media (max-width:640px){body{padding:12px}main{padding:14px}}'
             '@media (prefers-color-scheme:dark){body,main{background:#0B132B;color:#E8EEF5}section{background:#1C2541}th,td,table.fb tr{border-color:#2E3B5A}'
             'p.note,th{color:#9FB3C8}select,textarea{border-color:#2E3B5A}}'
             # 서버(메뉴 레일 있음): 팀 전광판과 같은 모양 (한 면, 상자 없이 가는 선, 알약 머리줄)
             'body:has(#qt-rail){padding:0}'
             'body:has(#qt-rail) main{max-width:none;min-height:100vh;border-radius:0;box-shadow:none;padding:0 32px 40px;background:rgba(255,255,255,.3);backdrop-filter:blur(24px);-webkit-backdrop-filter:blur(24px)}'
             'body:has(#qt-rail) h1{display:flex;align-items:center;min-height:80px;margin:0 -32px 4px;padding:14px 32px;border-bottom:1px solid rgba(19,27,43,.07)}'
             'body:has(#qt-rail) section{background:none;border-radius:0;padding:26px 0;margin:0;border-top:1px solid rgba(19,27,43,.07)}'
             'body:has(#qt-rail) h1+section{border-top:0}'
             'body:has(#qt-rail) h2{font-size:18px;font-weight:720;letter-spacing:-.02em}'
             'body:has(#qt-rail) th{background:rgba(19,27,43,.04);border-top:0}'
             'body:has(#qt-rail) th:first-child{border-radius:10px 0 0 10px}body:has(#qt-rail) th:last-child{border-radius:0 10px 10px 0}'
             'body:has(#qt-rail) th,body:has(#qt-rail) td{padding:10px;border-color:rgba(19,27,43,.07)}'
             'body:has(#qt-rail) select,body:has(#qt-rail) textarea{border-color:rgba(19,27,43,.12);background:rgba(255,255,255,.6)}'
             'body:has(#qt-rail) td button{background:#fff;border-radius:999px;box-shadow:0 1px 2px rgba(19,27,43,.06),0 6px 16px -8px rgba(47,74,99,.3)}'
             '@media (max-width:640px){body:has(#qt-rail) main{padding:0 14px 32px}body:has(#qt-rail) h1{margin:0 -14px 4px;padding:12px 14px}}'
             '@media (prefers-color-scheme:dark){body:has(#qt-rail) main{background:rgba(11,19,43,.35)}'
             'body:has(#qt-rail) section{background:none}body:has(#qt-rail) h1,body:has(#qt-rail) section,body:has(#qt-rail) th,body:has(#qt-rail) td{border-color:rgba(232,238,245,.08)}'
             'body:has(#qt-rail) th{background:rgba(232,238,245,.06)}body:has(#qt-rail) select,body:has(#qt-rail) textarea{background:rgba(232,238,245,.05);border-color:rgba(232,238,245,.12)}'
             'body:has(#qt-rail) td button{background:#5BC0BE;color:#0B132B;box-shadow:none}}')

ADMIN_JS = '''<script>
document.querySelectorAll('tr[data-id]').forEach((tr) => {
  const b = tr.querySelector('button'), s = tr.querySelector('[role=status]');
  b.onclick = async () => {
    const r = await fetch('/admin/feedback', {method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({id: tr.dataset.id, status: tr.querySelector('select').value, reply: tr.querySelector('textarea').value})});
    s.textContent = r.ok ? '저장함' : '실패';
  };
});
</script>'''


@app.get('/admin', include_in_schema=False)
def admin(request: Request):
    """관리 (주인만): 받은 의견, 계정, GPT 사용량, 자료 신선도"""
    e = html.escape
    fb = ''.join(
        f'<tr data-id="{e(f["id"])}"><td>{e(f["at"])}</td><td>{e(f.get("person") or f.get("email", ""))}</td>'
        f'<td class="txt">{e(f["text"])}</td><td><select aria-label="상태">'
        + ''.join(f'<option value="{k}"{" selected" if f["status"] == k else ""}>{v}</option>' for k, v in FB_STATUS.items())
        + f'</select></td><td><textarea aria-label="답장" maxlength="{FB_MAX}">{e(f.get("reply", ""))}</textarea></td>'
        '<td><button type="button">저장</button> <span role="status"></span></td></tr>'
        for f in sorted(sorted(fb_rows(), key=lambda f: f['at'], reverse=True), key=lambda f: f['status'] == 'done'))
    fb = fb or '<tr><td colspan="6">아직 받은 의견이 없습니다</td></tr>'
    users = ''.join(f'<tr><td>{e(m)}</td><td>{e(r)}</td><td>{e(auth.person_of(m) or "—")}</td><td>{e(str(c)[:10])}</td></tr>'
                    for m, c, r in auth.users())
    from tools import gpt_review
    limits = {'review': gpt_review.LIMIT, 'explain': gpt_review.EXPLAIN_LIMIT}
    gpt = ''.join(f'<tr><td>{d}</td>' + ''.join(f'<td>{t.get(k, 0)}' + (f' / {n}' if i == 0 else '') + '</td>'
                                                for k, n in limits.items()) + f'<td>{tok:,}</td></tr>'
                  for i, (d, t, tok) in enumerate(gpt_usage()))
    files = sorted((dashboard.DATA / 'artifact').glob('*.csv'), key=lambda p: p.stat().st_mtime, reverse=True)
    fresh = ''.join(f'<tr><td>{e(p.name)}</td><td{" class=old" if time.time() - p.stat().st_mtime > 3 * 86400 else ""}>'
                    f'{datetime.fromtimestamp(p.stat().st_mtime):%m-%d %H:%M} ({ago(p.stat().st_mtime)})</td></tr>' for p in files)
    fresh = fresh or '<tr><td colspan="2">자료 폴더가 비어 있습니다</td></tr>'
    body = (f'<main><h1>관리</h1>'
            f'<section><h2>받은 의견</h2><p class="note">반영함은 아래로. 답장을 쓰면 보낸 사람이 의견 보내기 창에서 봅니다.</p><div class="wrap"><table class="fb">'
            f'<tr><th>시각</th><th>보낸 사람</th><th>내용</th><th>상태</th><th>답장</th><th></th></tr>{fb}</table></div></section>'
            f'<section><h2>계정</h2><p class="note">추가·초대는 서버에서 <code>.venv/bin/python -m tools.add_user</code></p><div class="wrap"><table>'
            f'<tr><th>이메일</th><th>역할</th><th>전광판 이름</th><th>만든 날</th></tr>{users}</table></div></section>'
            f'<section><h2>GPT 사용량 (최근 7일)</h2><p class="note">오늘 줄의 / 뒤는 하루 상한. 돈은 platform.openai.com Usage에서</p><div class="wrap"><table>'
            f'<tr><th>날짜</th><th>주간 복기</th><th>이유 찾기</th><th>토큰</th></tr>{gpt}</table></div></section>'
            f'<section><h2>자료 신선도</h2><p class="note">윈도우가 평일 15:50·17:30·21:00에 올림. 3일 넘으면 빨간색</p><div class="wrap"><table>'
            f'<tr><th>파일</th><th>바뀐 때</th></tr>{fresh}</table></div></section></main>')
    return HTMLResponse('<!doctype html><html lang="ko"><head><meta charset="utf-8">'
                        '<meta name="viewport" content="width=device-width, initial-scale=1"><title>관리</title>'
                        f'<style>{ADMIN_CSS}</style></head><body>{topbar(request.state, "/admin")}{body}{ADMIN_JS}</body></html>')


@app.get('/_blob/{bid}', include_in_schema=False)
def blob(bid: str = Path(..., pattern=r'^[0-9a-f]{32}$')):
    """팀원 프로필 사진"""
    f = dashboard.DATA / 'artifact' / 'blobs' / f'{bid}.webp'
    return FileResponse(f, media_type='image/webp') if f.exists() else JSONResponse({'error': '없는 사진'}, 404)


# ------------------------------------------------------------ 로그인 화면 (2블록)
STYLE = '''body{font-family:"Pretendard Variable",Pretendard,-apple-system,BlinkMacSystemFont,system-ui,"Apple SD Gothic Neo","Malgun Gothic",sans-serif;background:radial-gradient(900px 600px at 8% -10%,#E3F3EE,transparent 60%) fixed,radial-gradient(700px 500px at 100% 0%,#EDE9FB,transparent 60%) fixed,radial-gradient(800px 600px at 95% 100%,#FCEEE6,transparent 60%) fixed,radial-gradient(700px 500px at 30% 110%,#E6F0FA,transparent 60%) #F3F8F6 fixed;color:#131B2B;margin:0;display:grid;place-items:center;min-height:100vh;letter-spacing:-.01em}
form,.box{background:#fff;padding:28px;border-radius:20px;box-shadow:0 30px 70px -30px rgba(0,0,0,.6);width:min(340px,calc(100vw - 32px));box-sizing:border-box}
h1{font-size:20px;margin:0 0 16px}label{display:block;font-size:13px;margin:12px 0 4px}
input{width:100%;padding:10px;border:1px solid #c9ced8;border-radius:8px;font-size:15px;box-sizing:border-box}
button{margin-top:18px;width:100%;padding:11px;border:0;border-radius:12px;background:#CFEAE0;color:#131B2B;font-weight:650;font-size:15px;cursor:pointer}
.msg{font-size:13px;margin:10px 0 0;color:#c0392b}.ok{color:#1b7a4a}a{font-size:13px;color:#2F4A63}p{font-size:14px}
@media (prefers-color-scheme:dark){body{background:#070C1E linear-gradient(180deg,#050916 0%,#0B132B 60%,#1C2541 100%) fixed;color:#E8EEF5}form,.box{background:#1C2541}
input{background:#0B132B;color:#E8EEF5;border-color:#2E3B5A}a{color:#5BC0BE}}'''


def screen(title, body, status=200):
    """로그인·찾기·재설정 화면의 틀. body에 넣는 값은 부르는 쪽에서 html.escape"""
    return HTMLResponse('<!doctype html><html lang="ko"><head><meta charset="utf-8">'
                        '<meta name="viewport" content="width=device-width,initial-scale=1">'
                        f'<title>{title} · 내 장부</title><link rel="stylesheet" href="https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/variable/pretendardvariable-dynamic-subset.min.css"><style>{STYLE}</style></head><body>{body}</body></html>', status)


def message(msg, ok=False):
    return f'<p class="msg{" ok" if ok else ""}" role="alert">{html.escape(msg)}</p>' if msg else ''


async def form(request):
    """application/x-www-form-urlencoded 본문 → dict (python-multipart 없이)"""
    q = parse_qs((await request.body()).decode('utf-8'), keep_blank_values=True)
    return {k: v[0] for k, v in q.items()}


LOGIN_FORM = (personal.ROOT / 'tools' / 'login_form.html').read_text(encoding='utf-8')


def login_screen(msg='', email='', status=200, ok=False):
    """tools/login_form.html (틀리면 비밀번호 칸이 흔들리고 빨간 밑줄)"""
    err = bool(msg) and not ok
    page = (LOGIN_FORM.replace('__EMAILCLS__', 'is-up' if email else '')
            .replace('__PWCLS__', 'is-err is-shake' if err else '')
            .replace('__PWINVALID__', 'aria-invalid="true" aria-describedby="login-msg"' if err else '')
            .replace('__MSGCLS__', ('is-on' if msg else '') + (' is-ok' if ok else ''))
            .replace('__MSG__', html.escape(msg)).replace('__EMAIL__', html.escape(email)))   # 입력값은 마지막에
    return screen('로그인', page, status)


@app.get('/login', include_in_schema=False)
def login_page(request: Request):
    if auth.session_user(request.cookies.get(COOKIE)):
        return RedirectResponse('/team', 303)
    done = request.query_params.get('reset')
    return login_screen('비밀번호를 바꿨습니다. 새 비밀번호로 로그인하세요' if done else '', ok=True)


@app.post('/login', include_in_schema=False)
async def login(request: Request):
    f = await form(request)
    try:
        token = auth.login(f.get('email', ''), f.get('password', ''), ip=request.client.host if request.client else None)
    except auth.AuthError as ex:
        log.info('로그인 실패 : %s (%s)', auth.normalize(f.get('email')), request.client.host if request.client else '-')
        return login_screen(str(ex), f.get('email', ''), 401)
    r = RedirectResponse('/team', 303)              # 로그인하면 누구나 팀 전광판부터 (주인은 위쪽 '내 장부' 링크로)
    r.set_cookie(COOKIE, token, max_age=auth.SESSION_DAYS * 86400, httponly=True, samesite='lax',
                 secure=os.getenv('AUTH_SECURE_COOKIE') == '1')
    return r


@app.post('/logout', include_in_schema=False)
def logout(request: Request):
    auth.logout(request.cookies.get(COOKIE))
    r = RedirectResponse('/login', 303)
    r.delete_cookie(COOKIE)
    return r


# ------------------------------------------------------------ 비밀번호 찾기
@app.get('/forgot', include_in_schema=False)
def forgot_page():
    return screen('비밀번호 찾기', f'''<form method="post" action="/forgot"><h1>비밀번호 찾기</h1>
<p>등록한 이메일을 넣으면 비밀번호를 다시 정하는 링크({auth.RESET_MINUTES}분 동안, 한 번만)를 보냅니다.</p>
<label for="email">이메일</label><input id="email" name="email" type="email" autocomplete="username" required>
<button>링크 보내기</button><p><a href="/login">로그인으로</a></p></form>''')


def send_reset(email, link):
    """메일 설정이 있으면 메일로, 없으면 서버 로그에 (관리자가 전달). 실패해도 화면에는 같은 안내"""
    host = os.getenv('SMTP_HOST')
    if not host:
        log.warning('비밀번호 재설정 링크 (메일 설정 없음, 직접 전해 주세요) : %s → %s', email, link)
        return
    m = EmailMessage()
    m['Subject'], m['From'], m['To'] = '[내 장부] 비밀번호 재설정', os.getenv('SMTP_FROM') or os.getenv('SMTP_USER'), email
    m.set_content(f'아래 링크에서 비밀번호를 다시 정하세요 ({auth.RESET_MINUTES}분 동안, 한 번만).\n\n{link}\n\n'
                  '직접 요청하지 않았다면 이 메일은 무시하세요. 비밀번호는 바뀌지 않습니다.')
    try:
        with smtplib.SMTP(host, int(os.getenv('SMTP_PORT') or 587), timeout=20) as s:
            s.starttls()
            if os.getenv('SMTP_USER'):
                s.login(os.getenv('SMTP_USER'), os.getenv('SMTP_PASSWORD', ''))
            s.send_message(m)
    except (OSError, smtplib.SMTPException) as ex:
        log.error('재설정 메일 보내기 실패 : %s (%s)', email, ex)


@app.post('/forgot', include_in_schema=False)
async def forgot(request: Request):
    email = auth.normalize((await form(request)).get('email'))
    token = auth.issue_reset(email)
    if token:
        base = (os.getenv('BASE_URL') or str(request.base_url)).rstrip('/')
        send_reset(email, f'{base}/reset?token={quote(token)}')
    # 등록 여부와 상관없이 같은 안내 (이 화면으로 가입된 이메일을 알아내지 못하게)
    return screen('비밀번호 찾기', '''<div class="box"><h1>확인해 주세요</h1>
<p>등록된 이메일이면 비밀번호 재설정 링크를 보냈습니다. 메일이 안 오면 관리자에게 물어보세요.</p>
<p><a href="/login">로그인으로</a></p></div>''')


def reset_screen(token, msg='', status=200):
    return screen('비밀번호 재설정', f'''<form method="post" action="/reset"><h1>새 비밀번호</h1>
<input type="hidden" name="token" value="{html.escape(token)}">
<label for="pw">새 비밀번호 ({auth.MIN_LENGTH}자 이상)</label>
<input id="pw" name="password" type="password" autocomplete="new-password" required minlength="{auth.MIN_LENGTH}">
<label for="pw2">한 번 더</label><input id="pw2" name="password2" type="password" autocomplete="new-password" required>
{message(msg)}<button>바꾸기</button></form>''', status)


def dead_link():
    return screen('비밀번호 재설정', '''<div class="box"><h1>링크가 만료됐습니다</h1>
<p>재설정 링크가 없거나 시간이 지났거나 이미 쓰였습니다.</p><p><a href="/forgot">비밀번호 찾기 다시 하기</a></p></div>''', 400)


@app.get('/reset', include_in_schema=False)
def reset_page(token: str = ''):
    return reset_screen(token) if auth.reset_email(token) else dead_link()


@app.post('/reset', include_in_schema=False)
async def reset(request: Request):
    f = await form(request)
    token = f.get('token', '')
    if not auth.reset_email(token):
        return dead_link()
    if f.get('password') != f.get('password2'):
        return reset_screen(token, '두 비밀번호가 다릅니다', 400)
    try:
        auth.use_reset(token, f.get('password', ''))
    except auth.AuthError as ex:
        return reset_screen(token, str(ex), 400)
    return RedirectResponse('/login?reset=1', 303)


if __name__ == '__main__':
    import uvicorn
    uvicorn.run(app, host='127.0.0.1', port=int(os.getenv('PERSONAL_API_PORT') or 8000))
