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
import smtplib
import threading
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
TOPBAR_CSS = ('.qt-topbar{display:flex;align-items:center;gap:4px;flex-wrap:wrap;max-width:1280px;margin:0 auto 10px;'
              'font:13px/1.4 system-ui,"Malgun Gothic",sans-serif;color:#6e6e73}'
              '.qt-topbar a{color:inherit;text-decoration:none;padding:5px 12px;border-radius:999px}'
              '.qt-topbar a:hover{background:rgba(127,127,127,.12)}'
              '.qt-topbar a[aria-current=page]{background:rgba(127,127,127,.18);font-weight:600}'
              '.qt-topbar .qt-sp{flex:1}.qt-topbar form{margin:0}'
              '.qt-topbar button{font:inherit;font-size:12px;padding:3px 10px;margin:0;width:auto;border:1px solid rgba(127,127,127,.4);'
              'border-radius:6px;background:none;color:inherit;cursor:pointer}')


def topbar(state, here):
    """모든 화면 맨 위의 같은 줄: 팀 전광판 · 내 장부(주인만) · 로그아웃. here는 지금 주소"""
    links = [('/team', '팀 전광판')] + ([('/', '내 장부')] if state.role == 'owner' else [])
    a = ''.join(f'<a href="{u}"{" aria-current=page" if u == here else ""}>{t}</a>' for u, t in links)
    return (f'<style>{TOPBAR_CSS}</style><nav class="qt-topbar" aria-label="화면">{a}<span class="qt-sp"></span>'
            '<span>자료는 주인 PC에서 장 마감 뒤 갱신</span>'
            '<form method="post" action="/logout"><button>로그아웃</button></form></nav>')


def uid(email):
    return 'u' + hashlib.sha256(email.encode('utf-8')).hexdigest()[:16]


def pid(name):
    """artifact_page.html의 pid()와 같은 문서 이름 ('p-' + UTF-8 base64, / → _, = 뗌)"""
    return 'p-' + base64.b64encode(name.encode('utf-8')).decode('ascii').replace('/', '_').rstrip('=')


def may_write(doc, data, state):
    """리액션은 누구나, 찜은 자기 목록만, 말풍선·전략 설명은 자기 이름 것만 (owner는 모두)"""
    kind, name = doc.rsplit('/', 1)
    if kind == 'data/team/reactions':
        return True
    if kind.startswith('data/users/'):
        mine = f'data/users/{uid(state.user)}/'
        if kind == mine + 'memos':                   # 매매 메모: 한 줄, 자기 목록에만
            return isinstance(data.get('text'), str) and len(data['text']) <= MEMO_MAX and isinstance(data.get('key'), str)
        return kind == mine + 'watch/people'
    if state.role == 'owner':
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
    me = json.dumps({'id': uid(st.user), 'person': st.person, 'owner': st.role == 'owner'}, ensure_ascii=False)
    me = me.replace('<', r'\u003c')                 # 이름에 </script>가 있어도 스크립트를 못 끊게
    # 화면이 누구인지 알게 (team_local.html의 흉내 스크립트보다 먼저 실행)
    return HTMLResponse(page.replace('<head>', f'<head><script>window.QT_USER = {me};</script>', 1))


@app.get('/team/data/{name}')
def team_data(name: str):
    """전광판 자료 하나 (data/artifact의 csv, strategy는 전략 요약)"""
    rows = None if name in PRIVATE else dashboard.team_data(name)
    return JSONResponse({'error': '없는 자료'}, 404) if rows is None else as_json(rows)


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


@app.get('/_blob/{bid}', include_in_schema=False)
def blob(bid: str = Path(..., pattern=r'^[0-9a-f]{32}$')):
    """팀원 프로필 사진"""
    f = dashboard.DATA / 'artifact' / 'blobs' / f'{bid}.webp'
    return FileResponse(f, media_type='image/webp') if f.exists() else JSONResponse({'error': '없는 사진'}, 404)


# ------------------------------------------------------------ 로그인 화면 (2블록)
STYLE = '''body{font-family:system-ui,sans-serif;background:#f6f7f9;color:#1d2330;margin:0;display:grid;place-items:center;min-height:100vh}
form,.box{background:#fff;padding:28px;border-radius:12px;box-shadow:0 2px 12px rgba(0,0,0,.08);width:min(340px,calc(100vw - 32px));box-sizing:border-box}
h1{font-size:20px;margin:0 0 16px}label{display:block;font-size:13px;margin:12px 0 4px}
input{width:100%;padding:10px;border:1px solid #c9ced8;border-radius:8px;font-size:15px;box-sizing:border-box}
button{margin-top:18px;width:100%;padding:11px;border:0;border-radius:8px;background:#2a78d6;color:#fff;font-size:15px;cursor:pointer}
.msg{font-size:13px;margin:10px 0 0;color:#c0392b}.ok{color:#1b7a4a}a{font-size:13px;color:#2a78d6}p{font-size:14px}
@media (prefers-color-scheme:dark){body{background:#14171c;color:#e6e8ec}form,.box{background:#1d2128}
input{background:#14171c;color:#e6e8ec;border-color:#3a404b}a{color:#5a9cf0}}'''


def screen(title, body, status=200):
    """로그인·찾기·재설정 화면의 틀. body에 넣는 값은 부르는 쪽에서 html.escape"""
    return HTMLResponse('<!doctype html><html lang="ko"><head><meta charset="utf-8">'
                        '<meta name="viewport" content="width=device-width,initial-scale=1">'
                        f'<title>{title} · 내 장부</title><style>{STYLE}</style></head><body>{body}</body></html>', status)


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
