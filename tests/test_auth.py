"""로그인 (서버 공부 2·4.5블록): 해시·잠금·세션·비밀번호 재설정(SQLite), 그리고 FastAPI 주소가 로그인 없이는 막히는지

    python -m unittest tests.test_auth
"""
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from tools import auth, personal, personal_api

EMAIL, PW = 'me@example.com', 'correct horse 1'


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.t = 1_000_000.0
        patches = [mock.patch.object(auth, 'DB', self.dir / 'auth.db'),
                   mock.patch.object(auth, 'now', lambda: self.t)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(shutil.rmtree, self.dir, True)
        auth.set_password(EMAIL, PW)


class Auth(Base):
    def test_hash_verifies_and_file_has_no_plaintext(self):
        h = auth.hash_password(PW)
        self.assertTrue(auth.verify_password(PW, h))
        self.assertFalse(auth.verify_password(PW + 'x', h))
        self.assertNotEqual(h, auth.hash_password(PW))                 # 사람마다·매번 다른 salt
        self.assertFalse(auth.verify_password(PW, 'garbage'))
        self.assertNotIn(PW.encode(), auth.DB.read_bytes())

    def test_short_password_and_bad_email_rejected(self):
        with self.assertRaises(auth.AuthError):
            auth.set_password('x@y.z', 'short')
        with self.assertRaises(auth.AuthError):
            auth.set_password('no-at-sign', PW)

    def test_wrong_password_and_unknown_email_look_the_same(self):
        with self.assertRaises(auth.AuthError) as a:
            auth.login(EMAIL, 'wrong password')
        with self.assertRaises(auth.AuthError) as b:
            auth.login('nobody@example.com', PW)
        self.assertEqual(str(a.exception), str(b.exception))

    def test_login_is_case_insensitive_and_logout_kills_session(self):
        tok = auth.login(' ME@Example.com ', PW)
        self.assertEqual(auth.session_user(tok), EMAIL)
        auth.logout(tok)
        self.assertIsNone(auth.session_user(tok))
        self.assertIsNone(auth.session_user('made-up'))

    def test_session_expires(self):
        tok = auth.login(EMAIL, PW)
        self.t += auth.SESSION_DAYS * 86400 + 1
        self.assertIsNone(auth.session_user(tok))

    def test_five_fails_lock_even_the_right_password_then_unlock(self):
        for _ in range(auth.MAX_FAILS):
            with self.assertRaises(auth.AuthError):
                auth.login(EMAIL, 'wrong password')
        with self.assertRaisesRegex(auth.AuthError, '잠겼'):
            auth.login(EMAIL, PW)
        self.t += auth.LOCK_SECONDS + 1
        self.assertTrue(auth.login(EMAIL, PW))

    def test_reset_is_single_use_expires_and_drops_sessions(self):
        tok = auth.login(EMAIL, PW)
        r = auth.issue_reset(EMAIL)
        self.assertNotIn(r.encode(), auth.DB.read_bytes())          # 토큰 원문은 저장 안 함
        self.assertEqual(auth.reset_email(r), EMAIL)
        auth.use_reset(r, 'brand new password')
        self.assertIsNone(auth.session_user(tok))                      # 예전 세션은 끊김
        self.assertTrue(auth.login(EMAIL, 'brand new password'))
        with self.assertRaises(auth.AuthError):
            auth.use_reset(r, 'another password 2')                    # 한 번만
        old, new = auth.issue_reset(EMAIL), auth.issue_reset(EMAIL)
        self.assertIsNone(auth.reset_email(old))                       # 새로 만들면 예전 링크 무효
        self.t += auth.RESET_MINUTES * 60 + 1
        self.assertIsNone(auth.reset_email(new))
        self.assertIsNone(auth.issue_reset('nobody@example.com'))

    def test_session_token_not_stored_and_removed_user_loses_session(self):
        tok = auth.login(EMAIL, PW)
        self.assertNotIn(tok.encode(), auth.DB.read_bytes())
        auth.remove_user(EMAIL)
        self.assertIsNone(auth.session_user(tok))                      # CASCADE로 세션도 같이 지워짐
        self.assertEqual(auth.users(), [])

    def test_every_attempt_is_logged_and_password_change_unlocks(self):
        for _ in range(auth.MAX_FAILS):
            with self.assertRaises(auth.AuthError):
                auth.login(EMAIL, 'wrong password', ip='1.2.3.4')
        with self.assertRaises(auth.AuthError):
            auth.login(EMAIL, PW, ip='1.2.3.4')
        with auth.db() as c:
            got = c.execute("SELECT event, COUNT(*) FROM logins WHERE ip = '1.2.3.4' GROUP BY event").fetchall()
        self.assertEqual(dict(got), {'fail': auth.MAX_FAILS, 'locked': 1})
        auth.set_password(EMAIL, 'another password 9')                 # 관리자가 비밀번호를 바꾸면 잠금도 풀림
        self.assertTrue(auth.login(EMAIL, 'another password 9'))

    def test_old_users_json_moves_into_new_db(self):
        import json
        db = self.dir / 'old' / 'auth.db'
        db.parent.mkdir()
        h = auth.hash_password(PW)
        (db.parent / 'users.json').write_text(json.dumps({'users': {EMAIL: {'hash': h, 'created': '2026-12-03T00:00:00'}}}),
                                             encoding='utf-8')
        self.assertEqual(auth.users(db), [(EMAIL, '2026-12-03T00:00:00')])
        self.assertTrue(auth.login(EMAIL, PW, path=db))


class Api(Base):
    def setUp(self):
        super().setUp()
        self.c = TestClient(personal_api.app)

    def login(self, pw=PW):
        return self.c.post('/login', data={'email': EMAIL, 'password': pw}, follow_redirects=False)

    def test_everything_closed_without_login(self):
        r = self.c.get('/', follow_redirects=False)
        self.assertEqual((r.status_code, r.headers['location']), (303, '/login'))
        for path in ('/data', '/history', '/watch', '/reports', '/me', '/docs', '/openapi.json',
                     '/bars?code=069500&from=20261201&to=20261202'):
            self.assertEqual(self.c.get(path).status_code, 401, path)
        self.c.cookies.set('session', 'forged')
        self.assertEqual(self.c.get('/data').status_code, 401)
        self.assertEqual(self.c.get('/login').status_code, 200)

    def test_login_cookie_then_logout(self):
        self.assertEqual(self.login('wrong password').status_code, 401)
        r = self.login()
        self.assertEqual(r.status_code, 303)
        cookie = r.headers['set-cookie'].lower()
        self.assertIn('httponly', cookie)
        self.assertIn('samesite=lax', cookie)
        with mock.patch.object(personal, 'watchlist', return_value={'w': 1}):
            self.assertEqual(self.c.get('/watch').json(), {'w': 1})
        self.assertEqual(self.c.get('/me').json(), {'email': EMAIL})
        self.c.post('/logout', follow_redirects=False)
        self.assertEqual(self.c.get('/watch').status_code, 401)

    def test_forgot_same_answer_and_reset_flow(self):
        with mock.patch.object(personal_api, 'send_reset') as send:
            a = self.c.post('/forgot', data={'email': 'nobody@example.com'})
            self.assertFalse(send.called)
            b = self.c.post('/forgot', data={'email': EMAIL})
            self.assertEqual(a.text, b.text)                           # 등록 여부를 안 알려 줌
            link = send.call_args[0][1]
        token = link.split('token=')[1]
        self.assertEqual(self.c.get('/reset?token=' + token).status_code, 200)
        self.assertEqual(self.c.get('/reset?token=bad').status_code, 400)
        bad = self.c.post('/reset', data={'token': token, 'password': 'new password 1', 'password2': 'different 1'})
        self.assertEqual(bad.status_code, 400)
        ok = self.c.post('/reset', data={'token': token, 'password': 'new password 1', 'password2': 'new password 1'},
                         follow_redirects=False)
        self.assertEqual(ok.headers['location'], '/login?reset=1')
        self.assertEqual(self.c.post('/reset', data={'token': token, 'password': 'x' * 12, 'password2': 'x' * 12}).status_code, 400)
        self.assertEqual(self.login('new password 1').status_code, 303)

    def test_login_screen_escapes_input(self):
        r = self.c.post('/login', data={'email': '"><script>x</script>', 'password': 'p'})
        self.assertNotIn('<script>x', r.text)


if __name__ == '__main__':
    unittest.main()
