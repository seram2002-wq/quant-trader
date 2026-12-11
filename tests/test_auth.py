"""로그인 (서버 공부 2·4.5블록): 해시·잠금·세션·비밀번호 재설정(SQLite), 그리고 FastAPI 주소가 로그인 없이는 막히는지

    python -m unittest tests.test_auth
"""
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from tools import auth, dashboard, personal, personal_api

EMAIL, PW = 'me@example.com', 'correct horse 1'
TEAM = 'mate@example.com'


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
        auth.set_password(EMAIL, PW, role='owner')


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
        self.assertEqual(auth.users(db), [(EMAIL, '2026-12-03T00:00:00', 'owner')])
        self.assertTrue(auth.login(EMAIL, PW, path=db))

    def test_roles_default_team_kept_on_password_change_and_old_db_becomes_owner(self):
        auth.set_password(TEAM, PW)
        self.assertEqual(dict((e, r) for e, _, r in auth.users()), {EMAIL: 'owner', TEAM: 'team'})
        auth.set_password(EMAIL, 'another password 9')                 # 역할을 안 주면 그대로
        self.assertEqual(auth.session(auth.login(EMAIL, 'another password 9'))[1], 'owner')
        self.assertTrue(auth.set_role(TEAM, 'owner'))
        self.assertFalse(auth.set_role('nobody@example.com', 'team'))
        with self.assertRaises(auth.AuthError):
            auth.set_role(TEAM, 'admin')
        import sqlite3
        old = self.dir / 'old45.db'                                    # 4.5블록 DB (role 칸 없음)
        con = sqlite3.connect(old)
        con.execute('CREATE TABLE users (email TEXT PRIMARY KEY, hash TEXT NOT NULL, created TEXT NOT NULL)')
        con.execute('INSERT INTO users VALUES (?, ?, ?)', (EMAIL, auth.hash_password(PW), 'x'))
        con.commit()
        con.close()
        self.assertEqual(auth.users(old), [(EMAIL, 'x', 'owner')])
        auth.set_password(TEAM, PW, path=old)
        self.assertEqual(dict((e, r) for e, _, r in auth.users(old))[TEAM], 'team')

    def test_one_ip_trying_many_emails_gets_locked_but_loopback_never(self):
        for i in range(auth.IP_MAX_FAILS):
            with self.assertRaises(auth.AuthError):
                auth.login(f'u{i}@example.com', 'wrong password', ip='203.0.113.9')   # 이메일마다 1번씩이라 계정 잠금은 안 걸림
        with self.assertRaisesRegex(auth.AuthError, '잠겼'):
            auth.login(EMAIL, PW, ip='203.0.113.9')                   # 맞는 비번이어도 그 IP는 막힘
        self.assertTrue(auth.login(EMAIL, PW, ip='198.51.100.7'))     # 다른 IP는 됨
        for i in range(auth.IP_MAX_FAILS):
            with self.assertRaises(auth.AuthError):
                auth.login(f'v{i}@example.com', 'wrong password', ip='127.0.0.1')
        self.assertTrue(auth.login(EMAIL, PW, ip='127.0.0.1'))
        self.t += auth.LOCK_SECONDS + 1
        self.assertTrue(auth.login(EMAIL, PW, ip='203.0.113.9'))

    def test_ipv6_counts_by_64_block(self):
        self.assertEqual(auth.ip_group('2001:2d8:220f:cb8c:6c46:c291:796e:78cc'), '2001:2d8:220f:cb8c::/64')
        self.assertEqual(auth.ip_group('::ffff:203.0.113.9'), '203.0.113.9')
        self.assertIsNone(auth.ip_group('::1'))
        for i in range(auth.IP_MAX_FAILS):                             # 끝자리만 바꿔 가며 = 매번 다른 주소
            with self.assertRaises(auth.AuthError):
                auth.login(f'u{i}@example.com', 'wrong password', ip=f'2001:db8:1:2::{i + 1:x}')
        with self.assertRaisesRegex(auth.AuthError, '잠겼'):
            auth.login(EMAIL, PW, ip='2001:db8:1:2:ffff::9')          # 같은 /64의 새 주소도 막힘
        self.assertTrue(auth.login(EMAIL, PW, ip='2001:db8:1:3::1'))  # 옆 /64는 됨

    def test_invite_makes_team_account_usable_only_through_link(self):
        tok = auth.invite(' Mate@Example.com ')
        self.assertEqual(dict((e, r) for e, _, r in auth.users())[TEAM], 'team')
        with self.assertRaises(auth.AuthError):
            auth.invite(TEAM)                                          # 이미 있는 계정
        self.t += (auth.INVITE_DAYS * 24 - 1) * 3600                   # 30분이 아니라 며칠 살아 있음
        auth.use_reset(tok, 'mate password 1')
        self.assertTrue(auth.login(TEAM, 'mate password 1'))
        with self.assertRaises(auth.AuthError):
            auth.use_reset(tok, 'again password 2')                    # 한 번만
        late = auth.invite('late@example.com')
        self.t += auth.INVITE_DAYS * 86400 + 1
        self.assertIsNone(auth.reset_email(late))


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
        self.assertEqual((r.status_code, r.headers['location']), (303, '/team'))   # 로그인하면 팀 전광판부터
        self.assertIn('href="/"', self.c.get('/team').text)              # 주인은 개인 장부로 가는 링크
        self.assertIn('href="/team"', self.c.get('/').text)            # 내 장부에서 팀으로 돌아가기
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

    def test_team_role_sees_only_team_board(self):
        auth.set_password(TEAM, PW)
        r = self.c.post('/login', data={'email': TEAM, 'password': PW}, follow_redirects=False)
        self.assertEqual(r.status_code, 303)
        r = self.c.get('/', follow_redirects=False)
        self.assertEqual((r.status_code, r.headers['location']), (303, '/team'))
        self.assertNotIn('내 장부</a>', self.c.get('/team').text)                       # 팀원에겐 개인 장부 링크 없음
        for path in ('/data', '/history', '/watch', '/reports', '/docs', '/openapi.json',
                     '/bars?code=069500&from=20261201&to=20261202', '/team/../data', '/teamx'):
            self.assertIn(self.c.get(path).status_code, (403, 404), path)
        self.assertEqual(self.c.get('/data').status_code, 403)
        page = self.c.get('/team')
        self.assertEqual(page.status_code, 200)
        self.assertIn('action="/logout"', page.text)
        self.assertNotIn('이 PC에서 보는', page.text)
        self.assertIsInstance(self.c.get('/team/data/strategy').json(), (dict, list))
        self.assertEqual(self.c.get('/team/data/no_such').status_code, 404)
        tag = self.c.get('/team/data/strategy').headers['etag']                         # 그대로면 다시 안 보냄
        self.assertEqual(self.c.get('/team/data/strategy', headers={'If-None-Match': 'W/' + tag}).status_code, 304)
        self.assertEqual(self.c.get('/me').json(), {'email': TEAM})
        self.assertEqual(self.c.get('/_blob/' + '0' * 32).status_code, 404)

    def test_team_store_saves_only_allowed_paths(self):
        auth.set_password(TEAM, PW)
        self.c.post('/login', data={'email': TEAM, 'password': PW})
        store = self.dir / 'store.json'
        with mock.patch.object(personal_api, 'TEAM_STORE', store):
            ok = self.c.post('/team/store', json={'path': 'data/team/reactions/a1', 'data': {'fire': 1}})
            self.assertEqual(ok.status_code, 200)
            self.assertEqual(self.c.get('/team/store?path=data/team/reactions').json(), [{'fire': 1, 'id': 'a1'}])
            for bad in ({'path': '../x/a', 'data': {}}, {'path': 'data/team/bubbles/a1', 'data': 'str'},
                        {'path': 'data/users/local/watch/people/a', 'data': {}}):
                self.assertEqual(self.c.post('/team/store', json=bad).status_code, 400)
            self.assertEqual(self.c.post('/team/store', content='{}', headers={'content-type': 'text/plain'}).status_code, 415)

    def test_team_member_edits_only_own_board(self):
        auth.set_password(TEAM, PW)
        auth.set_person(TEAM, '동균')
        self.c.post('/login', data={'email': TEAM, 'password': PW})
        page = self.c.get('/team').text
        self.assertIn('"person": "동균"', page)                       # 화면이 내 보드를 맨 앞에 둘 수 있게
        self.assertNotIn(TEAM, page)                                   # 이메일은 화면에 안 나감
        pid, uid = personal_api.pid, personal_api.uid(TEAM)
        self.assertEqual(pid('동균'), 'p-64+Z6reg')                    # artifact_page.html의 btoa 결과와 같아야 함
        store = self.dir / 'store.json'
        post = lambda path, data: self.c.post('/team/store', json={'path': path, 'data': data}).status_code   # noqa: E731
        with mock.patch.object(personal_api, 'TEAM_STORE', store):
            self.assertEqual(post(f'data/team/bubbles/{pid("동균")}', {'person': '동균', 'text': 'hi'}), 200)
            self.assertEqual(post(f'data/team/bubbles/{pid("민재")}', {'person': '민재', 'text': 'x'}), 403)
            self.assertEqual(post(f'data/team/bubbles/{pid("민재")}', {'person': '동균', 'text': 'x'}), 403)   # 이름만 바꿔 끼우기
            self.assertEqual(post(f'data/team/strategy/{pid("동균|v1")}', {'person': '동균', 'book': 'v1'}), 200)
            self.assertEqual(post(f'data/team/strategy/{pid("민재|v1")}', {'person': '민재', 'book': 'v1'}), 403)
            self.assertEqual(post(f'data/team/reactions/{pid("민재")}', {'person': '민재', 'fire': 1}), 200)   # 리액션은 누구나
            self.assertEqual(post(f'data/users/{uid}/watch/people/{pid("민재")}', {'person': '민재', 'on': True}), 200)
            other = personal_api.uid(EMAIL)
            self.assertEqual(post(f'data/users/{other}/watch/people/{pid("민재")}', {'person': '민재', 'on': True}), 403)
            self.assertEqual(self.c.get(f'/team/store?path=data/users/{other}/watch/people').status_code, 403)
            self.assertEqual(len(self.c.get(f'/team/store?path=data/users/{uid}/watch/people').json()), 1)
        auth.set_person(TEAM, '')
        with mock.patch.object(personal_api, 'TEAM_STORE', store):     # 이름이 없으면 말풍선도 못 고침
            self.assertEqual(post(f'data/team/bubbles/{pid("동균")}', {'person': '동균', 'text': 'hi'}), 403)

    def test_review_shows_only_my_trades_and_memos_are_private(self):
        auth.set_password(TEAM, PW)
        auth.set_person(TEAM, '동균')
        self.c.post('/login', data={'email': TEAM, 'password': PW})
        rows = [{'person': '동균', 'key': 'k1'}, {'person': '민재', 'key': 'k2'}]
        with mock.patch.object(dashboard, 'team_data', return_value=rows):
            self.assertEqual(self.c.get('/team/data/whatif').status_code, 404)        # 모두가 보는 주소로는 안 줌
            self.assertEqual(self.c.get('/team/mine/whatif').json(), [rows[0]])
            self.assertEqual(self.c.get('/team/mine/ranking').status_code, 404)
        uid, store = personal_api.uid(TEAM), self.dir / 'store.json'
        post = lambda path, data: self.c.post('/team/store', json={'path': path, 'data': data}).status_code   # noqa: E731
        with mock.patch.object(personal_api, 'TEAM_STORE', store):
            self.assertEqual(post(f'data/users/{uid}/memos/p-a', {'key': 'k1', 'text': '뉴스 보고 들어감'}), 200)
            self.assertEqual(post(f'data/users/{uid}/memos/p-a', {'key': 'k1', 'text': 'x' * 201}), 403)
            other = personal_api.uid(EMAIL)
            self.assertEqual(post(f'data/users/{other}/memos/p-a', {'key': 'k1', 'text': 'x'}), 403)
            self.assertEqual(self.c.get(f'/team/store?path=data/users/{other}/memos').status_code, 403)
            self.assertEqual(self.c.get(f'/team/store?path=data/users/{uid}/memos').json()[0]['text'], '뉴스 보고 들어감')

    def test_owner_sees_both(self):
        self.login()
        self.assertEqual(self.c.get('/', follow_redirects=False).status_code, 200)
        self.assertEqual(self.c.get('/team').status_code, 200)

    def test_feedback_reaches_admin_and_reply_comes_back_only_to_sender(self):
        auth.set_password(TEAM, PW)
        with mock.patch.object(personal_api, 'FEEDBACK', self.dir / 'fb.json'):
            self.c.post('/login', data={'email': TEAM, 'password': PW})
            page = self.c.get('/team').text
            self.assertIn('href="/team#mine"', page)
            self.assertIn('<small>팀원</small>', page)                                 # 메뉴 레일 아래 내 이름·역할
            self.assertNotIn('href="/admin"', page)                                   # 팀원에겐 관리 링크 없음
            self.assertEqual(self.c.get('/admin').status_code, 403)
            self.assertEqual(self.c.post('/admin/feedback', json={'id': 'x', 'status': 'done'}).status_code, 403)
            self.assertEqual(self.c.post('/team/feedback', json={'text': ' '}).status_code, 400)
            self.assertEqual(self.c.post('/team/feedback', data={'text': 'form'}).status_code, 400)
            self.assertEqual(self.c.post('/team/feedback', json={'text': '<b>차트가 안 떠요</b>'}).status_code, 200)
            fid = self.c.get('/team/feedback').json()[0]['id']
            self.assertNotIn('email', self.c.get('/team/feedback').json()[0])
            self.c.post('/logout')
            self.login()
            admin = self.c.get('/admin')
            self.assertEqual(admin.status_code, 200)
            self.assertIn('&lt;b&gt;차트가 안 떠요', admin.text)                      # 글은 이스케이프
            self.assertIn(TEAM, admin.text)                                           # 계정 표
            self.assertEqual(self.c.get('/team/feedback').json(), [])                 # 남의 의견은 내 목록에 없음
            self.assertEqual(self.c.post('/admin/feedback', json={'id': fid, 'status': 'bad'}).status_code, 400)
            self.assertEqual(self.c.post('/admin/feedback', json={'id': 'nope', 'status': 'done'}).status_code, 404)
            self.assertEqual(self.c.post('/admin/feedback', json={'id': fid, 'status': 'done', 'reply': '고쳤어요'}).status_code, 200)
            self.c.post('/logout')
            self.c.post('/login', data={'email': TEAM, 'password': PW})
            mine = self.c.get('/team/feedback').json()[0]
            self.assertEqual((mine['status'], mine['reply']), ('done', '고쳤어요'))
            with mock.patch.object(personal_api, 'FB_PER_DAY', 1):
                self.assertEqual(self.c.post('/team/feedback', json={'text': '또'}).status_code, 429)

    def test_login_screen_escapes_input(self):
        r = self.c.post('/login', data={'email': '"><script>x</script>', 'password': 'p'})
        self.assertNotIn('<script>x', r.text)


if __name__ == '__main__':
    unittest.main()
