"""로그인 (서버 공부 2블록, docs/server_plan.md): 비밀번호 해시, 사용자 파일, 세션, 5번 틀리면 잠금, 비밀번호 재설정

사용자 파일 data/auth/users.json (깃에 안 올라감):
    {"users": {이메일: {"hash": "scrypt$...", "created": "..."}},
     "resets": {토큰의 sha256: {"email": ..., "expires": 초}}}
비밀번호 원문과 재설정 토큰 원문은 어디에도 저장하지 않는다 (재설정 토큰은 sha256만).

세션은 서버 메모리 표 {무작위 토큰: (이메일, 만료)} → 쿠키에는 무작위 토큰만. 서명 키가 필요 없고 로그아웃하면 바로 무효.
shortcut: 세션·잠금 기록이 메모리라 서버를 다시 켜면 모두 로그아웃되고 잠금도 풀림. 여러 서버로 늘리거나 재시작이 잦아지면 파일·DB로
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
USERS = ROOT / 'data' / 'auth' / 'users.json'

N, R, P, DKLEN = 2 ** 14, 8, 1, 32           # scrypt 세기 (메모리 약 16MB, 한 번에 수십 ms)
MIN_LENGTH = 10
SESSION_DAYS = 7
MAX_FAILS, LOCK_SECONDS = 5, 15 * 60         # 15분 안에 5번 틀리면 15분 잠금
RESET_MINUTES = 30

now = time.time                               # 테스트에서 시간을 바꿔 끼운다
_lock = threading.Lock()
_sessions = {}                                # 토큰 → (이메일, 만료)
_fails = {}                                   # 이메일 → [틀린 시각...]


class AuthError(Exception):
    """화면에 그대로 보여 줘도 되는 오류 (비밀번호·토큰 값은 담지 않는다)"""


# ------------------------------------------------------------ 비밀번호 해시
def hash_password(password):
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(password.encode('utf-8'), salt=salt, n=N, r=R, p=P, dklen=DKLEN)
    enc = lambda b: base64.b64encode(b).decode('ascii')       # noqa: E731
    return f'scrypt${N}${R}${P}${enc(salt)}${enc(h)}'


def verify_password(password, stored):
    try:
        kind, n, r, p, salt, h = stored.split('$')
        if kind != 'scrypt':
            return False
        got = hashlib.scrypt(password.encode('utf-8'), salt=base64.b64decode(salt),
                             n=int(n), r=int(r), p=int(p), dklen=len(base64.b64decode(h)))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got, base64.b64decode(h))       # 걸리는 시간으로 맞은 글자 수를 못 알아내게


# 없는 이메일도 같은 시간이 걸리게 비교할 가짜 해시 (이메일이 있는지 시간으로 알아내지 못하게)
_DUMMY = hash_password(secrets.token_urlsafe(16))


def check_strength(password):
    if len(password) < MIN_LENGTH:
        raise AuthError(f'비밀번호는 {MIN_LENGTH}자 이상이어야 합니다')


def normalize(email):
    return (email or '').strip().lower()


# ------------------------------------------------------------ 사용자 파일
def load(path=None):
    path = path or USERS
    if not path.exists():
        return {'users': {}, 'resets': {}}
    d = json.loads(path.read_text(encoding='utf-8'))
    d.setdefault('users', {}), d.setdefault('resets', {})
    return d


def save(d, path=None):
    path = path or USERS
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, path)                     # 저장 중에 꺼져도 파일이 반쯤 쓰이지 않게


def set_password(email, password, path=None):
    """계정을 만들거나 비밀번호를 바꾼다. 그 사람의 세션·잠금·재설정 토큰은 모두 지운다"""
    email = normalize(email)
    if '@' not in email:
        raise AuthError('이메일 형식이 아닙니다')
    check_strength(password)
    with _lock:
        d = load(path)
        old = d['users'].get(email, {})
        d['users'][email] = {'hash': hash_password(password), 'created': old.get('created') or datetime.now().isoformat(timespec='seconds')}
        d['resets'] = {k: v for k, v in d['resets'].items() if v['email'] != email}
        save(d, path)
        _drop_sessions(email)
        _fails.pop(email, None)


def remove_user(email, path=None):
    email = normalize(email)
    with _lock:
        d = load(path)
        d['users'].pop(email, None)
        d['resets'] = {k: v for k, v in d['resets'].items() if v['email'] != email}
        save(d, path)
        _drop_sessions(email)


# ------------------------------------------------------------ 로그인 · 잠금
def locked(email):
    t = now()
    recent = [x for x in _fails.get(email, []) if t - x < LOCK_SECONDS]
    _fails[email] = recent
    return len(recent) >= MAX_FAILS


def login(email, password, path=None):
    """맞으면 세션 토큰. 틀리면 AuthError (없는 이메일과 틀린 비번은 같은 메시지)"""
    email = normalize(email)
    with _lock:
        if locked(email):
            raise AuthError(f'여러 번 틀려서 {LOCK_SECONDS // 60}분 동안 잠겼습니다. 잠시 뒤 다시 시도하세요')
    user = load(path)['users'].get(email)
    ok = verify_password(password or '', user['hash'] if user else _DUMMY) and user is not None
    with _lock:
        if not ok:
            _fails.setdefault(email, []).append(now())
            raise AuthError('이메일 또는 비밀번호가 틀렸습니다')
        _fails.pop(email, None)
        token = secrets.token_urlsafe(32)
        _sessions[token] = (email, now() + SESSION_DAYS * 86400)
        return token


def session_user(token):
    """쿠키의 토큰 → 이메일 (없거나 만료면 None)"""
    if not token:
        return None
    with _lock:
        s = _sessions.get(token)
        if s and s[1] > now():
            return s[0]
        _sessions.pop(token, None)
        return None


def logout(token):
    with _lock:
        _sessions.pop(token or '', None)


def _drop_sessions(email):
    for k in [k for k, (e, _) in _sessions.items() if e == email]:
        del _sessions[k]


# ------------------------------------------------------------ 비밀번호 재설정
def _digest(token):
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


def issue_reset(email, path=None):
    """재설정 토큰 원문 (등록된 이메일이 아니면 None). 새로 만들면 그 사람의 예전 토큰은 무효"""
    email = normalize(email)
    with _lock:
        d = load(path)
        if email not in d['users']:
            return None
        t = now()
        d['resets'] = {k: v for k, v in d['resets'].items() if v['email'] != email and v['expires'] > t}
        token = secrets.token_urlsafe(32)
        d['resets'][_digest(token)] = {'email': email, 'expires': t + RESET_MINUTES * 60}
        save(d, path)
        return token


def reset_email(token, path=None):
    """토큰이 살아 있으면 그 이메일 (재설정 화면에 보여 주기 전 확인용, 토큰은 그대로 둔다)"""
    v = load(path)['resets'].get(_digest(token or ''))
    return v['email'] if v and v['expires'] > now() else None


def use_reset(token, password, path=None):
    """토큰으로 비밀번호를 바꾼다. 토큰은 한 번 쓰면 끝"""
    email = reset_email(token, path)
    if not email:
        raise AuthError('재설정 링크가 없거나 만료됐습니다. 비밀번호 찾기를 다시 하세요')
    set_password(email, password, path)      # 토큰·세션·잠금도 여기서 지운다
    return email
