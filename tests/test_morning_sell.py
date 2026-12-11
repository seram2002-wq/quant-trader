"""다음 날 아침 매도: 오늘 첫 거래 전(현재가가 아직 전날 종가)에는 팔지 않는다

    python -m unittest tests.test_morning_sell
"""
import unittest
from datetime import datetime
from types import SimpleNamespace

import run


class MorningSell(unittest.TestCase):
    def runner(self, quote):
        r = run.Runner.__new__(run.Runner)                  # 장부·API 없이 morning_sell만
        r.broker = SimpleNamespace(positions={'069500': {'time': '2026-11-26 15:18:02', 'name': 'KODEX 200'}})
        r.quotes = SimpleNamespace(get=lambda code: quote)
        r.strategy = SimpleNamespace(morning_exit=0, morning_reason=lambda client, quote, t, default: default)
        r.client = None
        r.prices, r.sold = {}, []
        r.sell = lambda code, price, reason: r.sold.append(price)
        return r

    def test_waits_a_minute_and_sells_at_open(self):
        r = self.runner({'price': 83695, 'open': 83695, 'volume': 161396})   # 12/11 09:00:01, 거래량은 있는데 값은 전날 종가
        r.morning_sell(datetime(2026, 12, 11, 9, 0, 1))
        self.assertEqual(r.sold, [])
        r.quotes = SimpleNamespace(get=lambda code: {'price': 79700, 'open': 79995, 'volume': 297000})
        r.morning_sell(datetime(2026, 12, 11, 9, 1, 3))
        self.assertEqual(r.sold, [79995])                    # 그때 현재가가 아니라 오늘 시가

    def test_other_reasons_use_current_price(self):
        r = self.runner({'price': 84510, 'open': 84610, 'volume': 300000})
        r.strategy.morning_reason = lambda client, quote, t, default: '전날 밤 SOXX +5.08% → 9:02 매도'
        r.morning_sell(datetime(2026, 12, 10, 9, 2, 3))
        self.assertEqual(r.sold, [84510])

    def test_waits_for_first_trade(self):
        r = self.runner({'price': 80630, 'open': 0, 'volume': 0})
        r.morning_sell(datetime(2026, 11, 27, 9, 1, 2))
        self.assertEqual(r.sold, [])


class BuyFirst(unittest.TestCase):
    def test_overnight_runs_first_in_its_window(self):
        def runner(window):
            r = run.Runner.__new__(run.Runner)
            r.strategy = SimpleNamespace(buy_window=window, rebalance_time=None)
            return r
        rev, night = runner((-60, -30)), runner((-12, -10))
        now = datetime(2026, 12, 4, 15, 19, 55)
        self.assertEqual(sorted([rev, night], key=lambda r: not r.buying(now)), [night, rev])
        self.assertFalse(night.buying(datetime(2026, 12, 4, 15, 20, 0)))
        surge = runner((5, -15))
        surge.strategy.rebalance_time = -30                 # 급등주: 매수 창 안이어도 앞으로 오지 않음
        self.assertFalse(surge.buying(datetime(2026, 12, 4, 15, 0, 0)))


if __name__ == '__main__':
    unittest.main()
