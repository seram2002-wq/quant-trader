"""로그인 (서버 공부 2·4.5블록): 비밀번호 해시, 그리고 계정·세션·재설정 토큰·로그인 기록을 SQLite에

DB 파일 data/auth/auth.db (깃에 안 올라감). 표는 아래 SCHEMA.
비밀번호 원문도, 세션·재설정 토큰 원문도 저장하지 않는다 (토큰은 sha256만) → DB 파일이 새도 바로 쓸 수 있는 값이 없다.
잠금: 15분 안에, 마지막 로그인 성공·비밀번호 변경 뒤로 실패가 5번이면 잠금. logins 기록에서 계산하므로 서버를 다시 켜도 유지된다.
예전 users.json(2블록)이 있으면 DB를 처음 만들 때 계정을 옮긴다.

    sqlite3 data/auth/auth.db      (VM: sudo apt install sqlite3) 에서 직접 쿼리해 볼 수 있다
"""
import base64
import hashlib
import hmac
import json
import secrets
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / 'data' / 'auth' / 'auth.db'

N, R, P, DKLEN = 2 ** 14, 8, 1, 32           # scrypt 세기 (메모리 약 16MB, 한 번에 수십 ms)
MIN_LENGTH = 10
SESSION_DAYS = 7
MAX_FAILS, LOCK_SECONDS = 5, 15 * 60         # 15분 안에 5번 틀리면 15분 잠금
RESET_MINUTES = 30

now = time.time                               # 테스트에서 시간을 바꿔 끼운다

SCHEMA = '''
CREATE TABLE IF NOT EXISTS users (
    email   TEXT PRIMARY KEY,
    hash    TEXT NOT NULL,
    created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    email      TEXT NOT NULL REFERENCES users(email) ON DELETE CASCADE,
    expires    REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS resets (
    token_hash TEXT PRIMARY KEY,
    email      TEXT NOT NULL REFERENCES users(email) ON DELETE CASCADE,
    expires    REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS logins (            -- 없는 이메일로 시도한 것도 남기려고 users와 연결하지 않음
    id    INTEGER PRIMARY KEY,
    at    REAL NOT NULL,
    email TEXT NOT NULL,
    ip    TEXT,
    event TEXT NOT NULL CHECK (event IN ('ok', 'fail', 'locked', 'password'))
);
CREATE INDEX IF NOT EXISTS logins_email_at ON logins(email, at);
'''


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


def _digest(token):
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


# ------------------------------------------------------------ DB
@contextmanager
def db(path=None):
    """한 번 쓰고 닫는 연결. 블록이 끝나면 커밋, 예외가 나면 롤백 (한 블록 = 한 트랜잭션)"""
    path = path or DB
    new = not path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=10)
    try:
        con.execute('PRAGMA foreign_keys = ON')               # SQLite는 연결마다 켜야 ON DELETE CASCADE가 동작
        con.executescript(SCHEMA)
        old = path.with_name('users.json')
        if new and old.exists():
            with con:
                for e, u in json.loads(old.read_text(encoding='utf-8')).get('users', {}).items():
                    con.execute('INSERT OR IGNORE INTO users VALUES (?, ?, ?)', (e, u['hash'], u['created']))
        with con:
            yield con
    finally:
        con.close()


def _log(c, email, event, ip=None):
    c.execute('INSERT INTO logins (at, email, ip, event) VALUES (?, ?, ?, ?)', (now(), email, ip, event))


# ------------------------------------------------------------ 계정
def set_password(email, password, path=None):
    """계정을 만들거나 비밀번호를 바꾼다. 그 사람의 세션·재설정 토큰은 지우고, 잠금도 풀린다 ('password' 기록)"""
    email = normalize(email)
    if '@' not in email:
        raise AuthError('이메일 형식이 아닙니다')
    check_strength(password)
    h = hash_password(password)
    with db(path) as c:
        c.execute('INSERT INTO users VALUES (?, ?, ?) ON CONFLICT(email) DO UPDATE SET hash = excluded.hash',
                  (email, h, datetime.now().isoformat(timespec='seconds')))
        c.execute('DELETE FROM sessions WHERE email = ?', (email,))
        c.execute('DELETE FROM resets WHERE email = ?', (email,))
        _log(c, email, 'password')


def remove_user(email, path=None):
    with db(path) as c:
        c.execute('DELETE FROM users WHERE email = ?', (normalize(email),))    # 세션·재설정 토큰은 CASCADE로 같이


def users(path=None):
    """[(이메일, 만든 날)]"""
    with db(path) as c:
        return c.execute('SELECT email, created FROM users ORDER BY email').fetchall()


# ------------------------------------------------------------ 로그인 · 잠금
def _fails(c, email):
    """잠금 판단용: 15분 안에, 마지막 성공·비밀번호 변경 뒤로 틀린 횟수"""
    return c.execute('''
        SELECT COUNT(*) FROM logins
        WHERE email = ? AND event = 'fail' AND at > ?
          AND id > COALESCE((SELECT MAX(id) FROM logins WHERE email = ? AND event IN ('ok', 'password')), 0)
    ''', (email, now() - LOCK_SECONDS, email)).fetchone()[0]


def login(email, password, path=None, ip=None):
    """맞으면 세션 토큰. 틀리면 AuthError (없는 이메일과 틀린 비번은 같은 메시지). 시도는 모두 logins에 남긴다"""
    email = normalize(email)
    token = None
    with db(path) as c:
        if _fails(c, email) >= MAX_FAILS:
            event = 'locked'
        else:
            row = c.execute('SELECT hash FROM users WHERE email = ?', (email,)).fetchone()
            ok = verify_password(password or '', row[0] if row else _DUMMY) and row is not None
            event = 'ok' if ok else 'fail'
        _log(c, email, event, ip)
        if event == 'ok':
            token = secrets.token_urlsafe(32)
            c.execute('DELETE FROM sessions WHERE expires <= ?', (now(),))
            c.execute('INSERT INTO sessions VALUES (?, ?, ?)', (_digest(token), email, now() + SESSION_DAYS * 86400))
    # 기록이 커밋된 뒤에 오류를 낸다 (블록 안에서 내면 기록까지 롤백됨)
    if event == 'locked':
        raise AuthError(f'여러 번 틀려서 {LOCK_SECONDS // 60}분 동안 잠겼습니다. 잠시 뒤 다시 시도하세요')
    if event == 'fail':
        raise AuthError('이메일 또는 비밀번호가 틀렸습니다')
    return token


def session_user(token, path=None):
    """쿠키의 토큰 → 이메일 (없거나 만료면 None)"""
    if not token:
        return None
    with db(path) as c:
        row = c.execute('SELECT email FROM sessions WHERE token_hash = ? AND expires > ?',
                        (_digest(token), now())).fetchone()
    return row[0] if row else None


def logout(token, path=None):
    with db(path) as c:
        c.execute('DELETE FROM sessions WHERE token_hash = ?', (_digest(token or ''),))


# ------------------------------------------------------------ 비밀번호 재설정
def issue_reset(email, path=None):
    """재설정 토큰 원문 (등록된 이메일이 아니면 None). 새로 만들면 그 사람의 예전 토큰은 무효"""
    email = normalize(email)
    with db(path) as c:
        if not c.execute('SELECT 1 FROM users WHERE email = ?', (email,)).fetchone():
            return None
        c.execute('DELETE FROM resets WHERE email = ? OR expires <= ?', (email, now()))
        token = secrets.token_urlsafe(32)
        c.execute('INSERT INTO resets VALUES (?, ?, ?)', (_digest(token), email, now() + RESET_MINUTES * 60))
    return token


def reset_email(token, path=None):
    """토큰이 살아 있으면 그 이메일 (재설정 화면에 보여 주기 전 확인용, 토큰은 그대로 둔다)"""
    with db(path) as c:
        row = c.execute('SELECT email FROM resets WHERE token_hash = ? AND expires > ?',
                        (_digest(token or ''), now())).fetchone()
    return row[0] if row else None


def use_reset(token, password, path=None):
    """토큰으로 비밀번호를 바꾼다. 토큰은 한 번 쓰면 끝"""
    email = reset_email(token, path)
    if not email:
        raise AuthError('재설정 링크가 없거나 만료됐습니다. 비밀번호 찾기를 다시 하세요')
    set_password(email, password, path)      # 토큰·세션도 여기서 지우고 잠금도 풀린다
    return email
