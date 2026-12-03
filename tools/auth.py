"""로그인 (서버 공부 2·4.5블록): 비밀번호 해시, 그리고 계정·세션·재설정 토큰·로그인 기록을 SQLite에

DB 파일 data/auth/auth.db (깃에 안 올라감). 표는 아래 SCHEMA.
비밀번호 원문도, 세션·재설정 토큰 원문도 저장하지 않는다 (토큰은 sha256만) → DB 파일이 새도 바로 쓸 수 있는 값이 없다.
잠금: 15분 안에, 마지막 로그인 성공·비밀번호 변경 뒤로 실패가 5번이면 잠금. logins 기록에서 계산하므로 서버를 다시 켜도 유지된다.
IP 잠금 (6블록 Funnel): 한 IP가 15분 안에 (이메일 상관없이) 20번 틀리면 그 IP는 15분 동안 로그인 못 함 → 이메일을 바꿔 가며 찔러보기 막음.
  IPv6는 주소 하나가 아니라 앞 64비트(/64) 묶음으로 센다: 통신사는 기기 하나에 /64를 통째로 줘서 끝자리만 바꾸면 새 주소가 되므로.
  127.0.0.1처럼 이 기계 안에서 온 요청은 IP 잠금에서 뺀다 (프록시가 진짜 IP를 못 넘기면 모두가 같은 IP로 보여 다 같이 잠기므로).
예전 users.json(2블록)이 있으면 DB를 처음 만들 때 계정을 옮긴다.
역할 (6블록): owner는 모든 화면, team은 팀 전광판(/team)만. 새 계정은 team. role 칸이 없던 예전 DB의 계정은 owner로 옮긴다
(그때는 주인 혼자였으므로).
사람 이름 (person): 팀 전광판의 이름(세람·민재·동균·정현)과 계정을 잇는다. 전광판에서 자기 보드를 맨 앞에, 자기 것만 고치게.

    sqlite3 data/auth/auth.db      (VM: sudo apt install sqlite3) 에서 직접 쿼리해 볼 수 있다
"""
import base64
import hashlib
import hmac
import ipaddress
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
IP_MAX_FAILS = 20                             # 한 IP가 15분 안에 20번 틀리면 그 IP 잠금
RESET_MINUTES = 30
INVITE_DAYS = 3                               # 초대 링크는 팀원이 늦게 볼 수 있어서 길게
ROLES = ('owner', 'team')

now = time.time                               # 테스트에서 시간을 바꿔 끼운다

SCHEMA = '''
CREATE TABLE IF NOT EXISTS users (
    email   TEXT PRIMARY KEY,
    hash    TEXT NOT NULL,
    created TEXT NOT NULL,
    role    TEXT NOT NULL DEFAULT 'team' CHECK (role IN ('owner', 'team')),
    person  TEXT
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
CREATE INDEX IF NOT EXISTS logins_ip_at ON logins(ip, at);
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
        con.create_function('ip_group', 1, ip_group, deterministic=True)   # SQL 안에서 IPv6 /64 묶음 비교
        con.executescript(SCHEMA)
        if 'role' not in [r[1] for r in con.execute('PRAGMA table_info(users)')]:    # 4.5블록 DB → 역할 칸 추가
            with con:
                con.execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'team' CHECK (role IN ('owner', 'team'))")
                con.execute("UPDATE users SET role = 'owner'")
        if 'person' not in [r[1] for r in con.execute('PRAGMA table_info(users)')]:  # 6블록 → 사람 이름 칸 추가
            with con:
                con.execute('ALTER TABLE users ADD COLUMN person TEXT')
        old = path.with_name('users.json')
        if new and old.exists():
            with con:
                for e, u in json.loads(old.read_text(encoding='utf-8')).get('users', {}).items():
                    con.execute("INSERT OR IGNORE INTO users (email, hash, created, role) VALUES (?, ?, ?, 'owner')",
                                (e, u['hash'], u['created']))
        with con:
            yield con
    finally:
        con.close()


def _log(c, email, event, ip=None):
    c.execute('INSERT INTO logins (at, email, ip, event) VALUES (?, ?, ?, ?)', (now(), email, ip, event))


# ------------------------------------------------------------ 계정
def check_role(role):
    if role not in ROLES:
        raise AuthError(f'역할은 {"·".join(ROLES)} 중 하나입니다')


def set_password(email, password, path=None, role=None):
    """계정을 만들거나 비밀번호를 바꾼다. 그 사람의 세션·재설정 토큰은 지우고, 잠금도 풀린다 ('password' 기록)
    role을 안 주면 새 계정은 team, 있던 계정은 역할 그대로"""
    email = normalize(email)
    if '@' not in email:
        raise AuthError('이메일 형식이 아닙니다')
    check_strength(password)
    if role is not None:
        check_role(role)
    h = hash_password(password)
    with db(path) as c:
        c.execute('INSERT INTO users (email, hash, created, role) VALUES (?, ?, ?, ?) '
                  'ON CONFLICT(email) DO UPDATE SET hash = excluded.hash, role = COALESCE(?, role)',
                  (email, h, datetime.now().isoformat(timespec='seconds'), role or 'team', role))
        c.execute('DELETE FROM sessions WHERE email = ?', (email,))
        c.execute('DELETE FROM resets WHERE email = ?', (email,))
        _log(c, email, 'password')


def remove_user(email, path=None):
    with db(path) as c:
        c.execute('DELETE FROM users WHERE email = ?', (normalize(email),))    # 세션·재설정 토큰은 CASCADE로 같이


def set_role(email, role, path=None):
    """역할 바꾸기. 바로 다음 요청부터 적용 (세션마다 users에서 읽으므로). 없는 계정이면 False"""
    check_role(role)
    with db(path) as c:
        return c.execute('UPDATE users SET role = ? WHERE email = ?', (role, normalize(email))).rowcount == 1


def set_person(email, person, path=None):
    """전광판 이름 붙이기 (빈 값이면 떼기). 없는 계정이면 False"""
    person = (person or '').strip()
    if len(person) > 20:
        raise AuthError('이름이 너무 깁니다')
    with db(path) as c:
        return c.execute('UPDATE users SET person = ? WHERE email = ?', (person or None, normalize(email))).rowcount == 1


def person_of(email, path=None):
    with db(path) as c:
        row = c.execute('SELECT person FROM users WHERE email = ?', (normalize(email),)).fetchone()
    return row[0] if row else None


def users(path=None):
    """[(이메일, 만든 날, 역할)]"""
    with db(path) as c:
        return c.execute('SELECT email, created, role FROM users ORDER BY email').fetchall()


# ------------------------------------------------------------ 로그인 · 잠금
def _fails(c, email):
    """잠금 판단용: 15분 안에, 마지막 성공·비밀번호 변경 뒤로 틀린 횟수"""
    return c.execute('''
        SELECT COUNT(*) FROM logins
        WHERE email = ? AND event = 'fail' AND at > ?
          AND id > COALESCE((SELECT MAX(id) FROM logins WHERE email = ? AND event IN ('ok', 'password')), 0)
    ''', (email, now() - LOCK_SECONDS, email)).fetchone()[0]


def ip_group(ip):
    """잠금을 세는 단위: IPv4는 주소 그대로, IPv6는 /64 묶음. 주소가 아니거나 이 기계 안 주소면 None (잠금 안 함)"""
    try:
        a = ipaddress.ip_address(ip or '')
    except ValueError:                        # 주소가 아님 (테스트 클라이언트 'testclient' 등)
        return None
    a = getattr(a, 'ipv4_mapped', None) or a  # ::ffff:1.2.3.4 → 1.2.3.4
    if a.is_loopback:
        return None
    return str(a) if a.version == 4 else str(ipaddress.ip_network(f'{a}/64', strict=False))


def _ip_locked(c, ip):
    """그 IP(IPv6는 /64 묶음)가 LOCK_SECONDS 안에 이메일 상관없이 IP_MAX_FAILS번 넘게 틀렸나"""
    group = ip_group(ip)
    if not group:
        return False
    return c.execute("SELECT COUNT(*) FROM logins WHERE event = 'fail' AND at > ? AND ip_group(ip) = ?",
                     (now() - LOCK_SECONDS, group)).fetchone()[0] >= IP_MAX_FAILS


def login(email, password, path=None, ip=None):
    """맞으면 세션 토큰. 틀리면 AuthError (없는 이메일과 틀린 비번은 같은 메시지). 시도는 모두 logins에 남긴다"""
    email = normalize(email)
    token = None
    with db(path) as c:
        if _fails(c, email) >= MAX_FAILS or _ip_locked(c, ip):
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


def session(token, path=None):
    """쿠키의 토큰 → (이메일, 역할, 전광판 이름) (없거나 만료면 None)"""
    if not token:
        return None
    with db(path) as c:
        return c.execute('SELECT s.email, u.role, u.person FROM sessions s JOIN users u USING (email) '
                         'WHERE s.token_hash = ? AND s.expires > ?', (_digest(token), now())).fetchone()


def session_user(token, path=None):
    """쿠키의 토큰 → 이메일 (없거나 만료면 None)"""
    s = session(token, path)
    return s[0] if s else None


def logout(token, path=None):
    with db(path) as c:
        c.execute('DELETE FROM sessions WHERE token_hash = ?', (_digest(token or ''),))


# ------------------------------------------------------------ 비밀번호 재설정
def issue_reset(email, path=None, minutes=RESET_MINUTES):
    """재설정 토큰 원문 (등록된 이메일이 아니면 None). 새로 만들면 그 사람의 예전 토큰은 무효"""
    email = normalize(email)
    with db(path) as c:
        if not c.execute('SELECT 1 FROM users WHERE email = ?', (email,)).fetchone():
            return None
        c.execute('DELETE FROM resets WHERE email = ? OR expires <= ?', (email, now()))
        token = secrets.token_urlsafe(32)
        c.execute('INSERT INTO resets VALUES (?, ?, ?)', (_digest(token), email, now() + minutes * 60))
    return token


def invite(email, path=None):
    """team 계정을 만들고 초대 토큰 (INVITE_DAYS일, 한 번). 처음 비밀번호는 아무도 모르는 무작위 값 → 링크로만 정한다"""
    email = normalize(email)
    if any(e == email for e, _, _ in users(path)):
        raise AuthError('이미 있는 계정입니다 (비밀번호를 다시 정하게 하려면 reset)')
    set_password(email, secrets.token_urlsafe(32), path, role='team')
    return issue_reset(email, path, minutes=INVITE_DAYS * 24 * 60)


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
