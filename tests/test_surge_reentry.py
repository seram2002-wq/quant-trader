"""급등주 v3 재진입: 감시 등록, 감시 상태 재생, 세 신호, 재진입 손절선, 하루·시도 제한

    python -m unittest tests.test_surge_reentry
"""
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from strategies import surge


def bars(closes, lows=None, vol=1_000_000, start=date(2026, 9, 1)):
    return [{'date': (start + timedelta(days=i)).strftime('%Y%m%d'), 'open': c, 'high': c + 50,
             'low': (lows[i] if lows else c - 50), 'close': c, 'volume': vol} for i, c in enumerate(closes)]


def q(code='000001', price=10000, low=None, volume=1_000_000):
    return {'code': code, 'price': price, 'open': price, 'high': price + 50, 'low': low or price - 50,
            'volume': volume, 'value': 2e10, 'mcap': 1e12, 'per': 10.0, 'pbr': 1.0}


class Rules(unittest.TestCase):
    def test_reference_level_is_highest_close_below_buy(self):
        r = bars([9000] * 10 + [9800, 9500, 10300, 9900])
        self.assertEqual(surge.reference_level(r, r[-1]['date'], 10200), 9800)   # 매수일 전, 10300은 매수가 위라 제외
        self.assertIsNone(surge.reference_level(r, r[0]['date'], 10200))

    def test_campaign_window_and_end(self):
        L = 10000
        r = bars([9900, 9600, 9700, 10100])                               # 9600 < 9700(L×0.97) → 확인 기간, 10100에서 회복
        st = surge.campaign(r, L, r[0]['date'])
        self.assertTrue(st['below'])
        self.assertIsNone(st['window'])
        self.assertIsNone(st['ended'])
        st = surge.campaign(bars([9600, 8900]), L, '20260901')          # L × 0.90 아래 → 끝
        self.assertEqual(st['ended'], 'deep')
        st = surge.campaign(bars([9600, 9650, 9650, 9650, 9650, 9650]), L, '20260901')
        self.assertEqual(st['ended'], 'expire')

    def test_signals(self):
        L = 10000
        r = bars([10500] * 59 + [9950])                                   # 전일 종가 L 아래
        st = {'window': None, 'window_low': None, 'below': True}
        sig = surge.reentry_signal(r, L, st, q(price=10200), regime=1)
        self.assertEqual(sig[0], '재돌파')
        self.assertAlmostEqual(sig[1], max(max(9700, 9180), 10200 * 0.93))
        self.assertIsNone(surge.reentry_signal(r, L, st, q(price=10400), regime=1))       # L × 1.03 넘음
        r = bars([11500] * 50 + [10200] * 10)                             # 전일 ≥ L, 60일 고가 11550
        sig = surge.reentry_signal(r, L, dict(st, below=False), q(price=10100, low=9900), regime=1)
        self.assertEqual(sig[0], '눌림 지지')                             # 손익비 0.8×1450/400 = 2.9
        st = {'window': 2, 'window_low': 9400, 'below': True}
        self.assertIsNone(surge.reentry_signal(r, L, st, q(price=10100, volume=500_000), regime=3))   # 거래량 부족
        sig = surge.reentry_signal(r, L, st, q(price=10100, volume=900_000), regime=3)
        self.assertEqual(sig[0], '흔들기 후 회복')
        self.assertAlmostEqual(sig[1], max(9400 * 0.99, 10100 * 0.95))


class Book(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        surge.SHARED.update(day=datetime.now().strftime('%Y%m%d'), regime=1, leaders=set(), value_rank={},
                            sector={}, names={}, scan=[], hist={}, answers={})
        self.s = surge.SurgeReentry()
        self.s.log = lambda *a: None
        self.s.state_path = lambda: self.tmp / 'reentry.json'

    def test_stop_registers_then_rebuys_with_own_stop(self):
        s = self.s
        r = bars([9000] * 40 + [9900] * 19 + [10300], start=date(2026, 9, 1))
        bought = r[-1]['date']
        pos = {'avg_price': 10300, 'qty': 10, 'high': 10300, 'name': '종목', 'time': f'{bought[:4]}-{bought[4:6]}-{bought[6:]} 15:01:00'}
        why = s.should_sell({'rows': r}, pos, q(price=9500), now=datetime(2026, 11, 2, 10, 0))
        self.assertIn('손절', why)
        w = s.load()['watches'][0]
        self.assertEqual((w['L'], w['start']), (9900, '20261102'))
        # 다음 날들: L 아래로 마감했다가 오늘 재돌파
        hist = r + bars([9800, 9850], start=date(2026, 11, 2))
        surge.SHARED['hist'] = {'000001': hist}
        client = SimpleNamespace(get_price=lambda code: q(price=10000), get_ohlc=lambda code: [])
        ok = {'enter': True, 'score': 8, 'rationale': '근거', 'risks': '', 'valuation': '', 'sector_view': ''}
        with mock.patch.object(surge, 'datetime', wraps=datetime) as dt, \
                mock.patch('trader.gpt.ask', return_value=ok), \
                mock.patch.object(surge, 'recent_news', return_value=[]), \
                mock.patch.object(surge, 'recent_disclosures', return_value=[]):
            dt.now.return_value = datetime(2026, 11, 4, 15, 0)
            surge.SHARED['day'] = '20261104'
            targets, report = s.targets(client, {}, 10)
        self.assertEqual([t['code'] for t in targets], ['000001'])
        self.assertIn('재진입 재돌파 (1/3번째', targets[0]['reason'])
        st = s.load()
        self.assertAlmostEqual(st['stops']['000001'], max(max(9900 * 0.97, 9000), 10000 * 0.93))
        # 재진입 손절선 × 0.995 아래면 매도, 시도에 기록, 새 감시는 안 만듦
        why = s.should_sell({'rows': hist}, dict(pos, avg_price=10000), q(price=9500), now=datetime(2026, 11, 5, 10, 0))
        self.assertIn('재진입 손절', why)
        st = s.load()
        self.assertEqual(len(st['watches']), 1)
        self.assertEqual(st['watches'][0]['attempts'][0]['exit'], '20261105')
        self.assertNotIn('000001', st['stops'])

    def test_no_signal_on_stop_day(self):
        s = self.s
        today = datetime.now().strftime('%Y%m%d')
        s.save({'watches': [{'code': '000001', 'name': '종목', 'L': 9900, 'start': today, 'attempts': []}], 'stops': {}})
        self.assertEqual(s.reentries(None, set(), today, 2), [])


if __name__ == '__main__':
    unittest.main()
