"""개인 페이지 FastAPI 판: 주소마다 자료 함수로 잘 이어지는지, 잘못된 입력은 막는지

    python -m unittest tests.test_personal_api
"""
import unittest
from unittest import mock

from fastapi.testclient import TestClient

from tools import auth, personal, personal_api


class Api(unittest.TestCase):
    def setUp(self):
        self.c = TestClient(personal_api.app)
        p = mock.patch.object(auth, 'session', return_value=('me@example.com', 'owner', '세람'))   # 로그인한 셈 (로그인 자체는 test_auth)
        p.start()
        self.addCleanup(p.stop)

    def test_page_is_html(self):
        r = self.c.get('/')
        self.assertEqual(r.status_code, 200)
        self.assertIn('text/html', r.headers['content-type'])
        self.assertIn('내 장부', r.text)

    def test_data_passes_day_and_rejects_bad_day(self):
        with mock.patch.object(personal, 'data', return_value={'day': '20261203'}) as f:
            self.assertEqual(self.c.get('/data?day=20261203').json(), {'day': '20261203'})
            f.assert_called_with('20261203')
            self.c.get('/data')
            f.assert_called_with(None)                                 # 비우면 가장 최근 날
            self.assertEqual(self.c.get('/data?day=2026-12-03').status_code, 422)
            self.assertEqual(f.call_count, 2)                          # 잘못된 날짜는 자료 함수까지 안 감

    def test_bars_checks_code_and_dates(self):
        with mock.patch.object(personal, 'trade_bars', return_value={'bars': [], 'missing': []}) as f:
            self.assertEqual(self.c.get('/bars?code=069500&from=20261201&to=20261202').status_code, 200)
            f.assert_called_with('069500', '20261201', '20261202')
            for bad in ('code=../etc&from=20261201&to=20261202', 'code=069500&from=1201&to=20261202', 'code=069500'):
                self.assertEqual(self.c.get('/bars?' + bad).status_code, 422, bad)
            self.assertEqual(f.call_count, 1)

    def test_tabs_keep_odd_values_as_text(self):
        from datetime import date
        with mock.patch.object(personal, 'history', return_value={'d': date(2026, 12, 3)}):
            self.assertEqual(self.c.get('/history').json(), {'d': '2026-12-03'})


if __name__ == '__main__':
    unittest.main()


class Bubbles(unittest.TestCase):
    def test_owner_writes_only_own_bubble(self):
        from types import SimpleNamespace as NS
        owner = NS(user='a@x', role='owner', person='세람')
        mine = {'person': '세람', 'text': 'hi'}
        other = {'person': '민재', 'text': 'hi'}
        self.assertTrue(personal_api.may_write(f"data/team/bubbles/{personal_api.pid('세람')}", mine, owner))
        self.assertFalse(personal_api.may_write(f"data/team/bubbles/{personal_api.pid('민재')}", other, owner))
        self.assertTrue(personal_api.may_write('data/team/strategy/x', {'person': '민재'}, owner))   # 전략 설명은 주인이 계속 고침
