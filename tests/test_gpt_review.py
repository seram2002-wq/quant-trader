"""GPT 주간 복기: 그 사람 거래·메모만 들어가는지, 살 때 GPT 근거는 owner만, 한 주 한 번, 서버는 본인 복기만 주는지

    python -m unittest tests.test_gpt_review
"""
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from tools import auth, gpt_review, personal_api

ROWS = [
    {'person': '동균', 'week': '20261130', 'book': 'v1', 'code': '000660', 'name': 'SK하이닉스', 'key': 'k1',
     'buy_day': '20261201', 'buy_hhmm': '0930', 'sell_day': '20261202', 'sell_hhmm': '1000', 'qty': '10',
     'buy': '100', 'sell': '95', 'actual': '-5.0', 'stop2': '-2.0', 'stop3': '-3.0', 'take3': '', 'late15': '-4.0'},
    {'person': '민재', 'week': '20261130', 'book': 'v1', 'code': '005930', 'name': '삼성전자', 'key': 'k2',
     'buy_day': '20261201', 'buy_hhmm': '0930', 'sell_day': '20261202', 'sell_hhmm': '1000', 'qty': '1',
     'buy': '100', 'sell': '101', 'actual': '1.0', 'stop2': '1.0', 'stop3': '1.0', 'take3': '1.0', 'late15': ''},
]
STRATEGY = [{'person': '동균', 'strategy': '모멘텀', 'entry': '20일 신고가'},
            {'person': '동균', 'book': 'v1', 'strategy': '모멘텀 v1', 'entry': '신고가 + 거래량 2배'}]
EXPLAIN = {'conclusion': 'c', 'story': 's', 'strategy_check': [], 'causes': [], 'what_if': 'w', 'fixes': [], 'caution': 'x'}
BARS = {'bars': [{'day': '20261201', 'hhmm': '0930', 'close': 100.0, 'high': 101.0, 'low': 99.0},
                 {'day': '20261202', 'hhmm': '1000', 'close': 95.0, 'high': 96.0, 'low': 94.0},
                 {'day': '20261202', 'hhmm': '1030', 'close': 97.0, 'high': 98.0, 'low': 95.0}], 'missing': []}
ANSWER = {'summary': 's', 'went_well': [], 'went_wrong': ['w'], 'patterns': [], 'ideas': []}


class Review(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        for p in (mock.patch.object(gpt_review, 'OUT', self.dir / 'reviews'),
                  mock.patch.object(personal_api, 'REVIEWS', self.dir / 'reviews'),
                  mock.patch.object(auth, 'DB', self.dir / 'auth.db'),
                  mock.patch.object(gpt_review.d, 'team_data', side_effect=lambda n: STRATEGY if n == 'strategy' else ROWS),
                  mock.patch.object(gpt_review.personal, 'trade_bars', return_value=BARS),
                  mock.patch.object(gpt_review.d, 'store_rows', return_value=[{'key': 'k1', 'text': '뉴스 보고 들어감'}]),
                  mock.patch.object(gpt_review, 'gpt_reasons', return_value={('20261201', '000660'): '매수 8점: 근거'})):
            p.start()
            self.addCleanup(p.stop)

    def test_prompt_has_only_that_person_and_reasons_only_for_owner(self):
        with mock.patch.object(gpt_review.gpt, 'ask', return_value=ANSWER) as ask:
            path = gpt_review.review('a@example.com', 'team', '동균', '20261130', log=lambda *_: None)
            user = ask.call_args[0][1]
        self.assertIn('SK하이닉스', user)
        self.assertNotIn('삼성전자', user)                         # 다른 사람 거래는 안 들어감
        self.assertIn('뉴스 보고 들어감', user)
        self.assertNotIn('살 때 GPT', user)                        # 팀원은 주인 PC의 GPT 근거가 없음
        self.assertIn('진입 조건: 신고가 + 거래량 2배', user)              # 그 사람·장부의 전략 설명
        self.assertIn('손절 -2%: 계산된 1건, 실제 -50원 → 만약 -20원', user)
        self.assertTrue(path.exists())
        with mock.patch.object(gpt_review.gpt, 'ask') as again:
            self.assertIsNone(gpt_review.review('a@example.com', 'team', '동균', '20261130'))   # 한 주 한 번
            self.assertFalse(again.called)
        with mock.patch.object(gpt_review.gpt, 'ask', return_value=ANSWER) as ask:
            gpt_review.review('b@example.com', 'owner', '동균', '20261130', log=lambda *_: None)
            self.assertIn('살 때 GPT 판단: 매수 8점', ask.call_args[0][1])
        self.assertIsNone(gpt_review.review('c@example.com', 'team', '정현', '20261130', log=lambda *_: None))   # 거래 없음

    def test_server_gives_only_my_reviews(self):
        with mock.patch.object(gpt_review.gpt, 'ask', return_value=ANSWER):
            gpt_review.review('a@example.com', 'team', '동균', '20261130', log=lambda *_: None)
        c = TestClient(personal_api.app)
        auth.set_password('b@example.com', 'scratch pass 1')
        auth.set_person('b@example.com', '민재')
        c.post('/login', data={'email': 'b@example.com', 'password': 'scratch pass 1'})
        self.assertEqual(c.get('/team/mine/review').json(), [])                         # 남의 복기는 안 보임
        auth.set_password('a@example.com', 'scratch pass 1')
        c.post('/logout')
        c.post('/login', data={'email': 'a@example.com', 'password': 'scratch pass 1'})
        self.assertEqual(c.get('/team/mine/review').json()[0]['went_wrong'], ['w'])

    def test_explain_only_my_trade_cached_and_capped(self):
        with mock.patch.object(gpt_review.gpt, 'ask', return_value=EXPLAIN) as ask:
            self.assertEqual(gpt_review.explain('a@example.com', 'team', '동균', 'k1', log=lambda *_: None)['conclusion'], 'c')
            user = ask.call_args[0][1]
            gpt_review.explain('a@example.com', 'team', '동균', 'k1', log=lambda *_: None)
            self.assertEqual(ask.call_count, 1)                                  # 저장된 것
            with self.assertRaises(LookupError):
                gpt_review.explain('a@example.com', 'team', '동균', 'k2')        # 민재 거래
        self.assertIn('신고가 + 거래량 2배', user)
        self.assertIn('보유 중 최고 101원(+1.0%', user)
        self.assertIn('판 뒤 그날', user)
        self.assertIn('뉴스 보고 들어감', user)
        rows = [dict(ROWS[0], key=f'x{i}') for i in range(6)]
        with mock.patch.object(gpt_review.d, 'team_data', return_value=rows),              mock.patch.object(gpt_review.gpt, 'ask', return_value=EXPLAIN):
            for i in range(gpt_review.EXPLAIN_PER_USER - 1):
                gpt_review.explain('a@example.com', 'team', '동균', f'x{i}', log=lambda *_: None)
            with self.assertRaises(gpt_review.gpt.GPTError):
                gpt_review.explain('a@example.com', 'team', '동균', 'x5')       # 하루 상한

    def test_server_explain_and_bars_only_mine(self):
        c = TestClient(personal_api.app)
        auth.set_password('a@example.com', 'scratch pass 1')
        auth.set_person('a@example.com', '동균')
        c.post('/login', data={'email': 'a@example.com', 'password': 'scratch pass 1'})
        self.assertEqual(c.get('/team/mine/bars', params={'key': 'k2'}).status_code, 404)        # 남의 거래
        self.assertEqual(c.get('/team/mine/bars', params={'key': 'k1'}).json()['bars'][0]['close'], 100.0)
        self.assertEqual(c.post('/team/mine/explain', json={'key': 'k2'}).status_code, 404)
        self.assertEqual(c.post('/team/mine/explain', content='key=k1').status_code, 415)
        with mock.patch.object(gpt_review.gpt, 'ask', return_value=EXPLAIN):
            self.assertEqual(c.post('/team/mine/explain', json={'key': 'k1'}).json()['key'], 'k1')
        self.assertEqual([e['key'] for e in c.get('/team/mine/explain').json()], ['k1'])
        self.assertEqual(c.get('/team/mine/review').json(), [])              # 설명은 주간 복기 목록에 안 섞임


if __name__ == '__main__':
    unittest.main()
