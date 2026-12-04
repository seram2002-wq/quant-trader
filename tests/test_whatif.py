"""'만약에' 계산: 손절·익절·늦게 사기가 분봉대로 나오는지, 분봉이 빠진 날은 빈 칸인지

    python -m unittest tests.test_whatif
"""
import unittest
from unittest import mock

import pandas as pd

from tools import whatif


def bars(rows):
    return pd.DataFrame(rows, columns=['hhmm', 'open', 'high', 'low', 'close'])


class WhatIf(unittest.TestCase):
    def test_stop_and_take(self):
        path = [(100, 101, 99), (99, 99.5, 97.5), (97, 98, 96)]
        self.assertEqual(whatif.exit_price(path, 100, -0.02), 98)           # 두 번째 분에 98 닿음
        self.assertEqual(whatif.exit_price([(95, 96, 94)], 100, -0.02), 95)  # 시가가 이미 아래면 시가
        self.assertIsNone(whatif.exit_price(path, 100, 0.03))               # 안 닿으면 실제 그대로
        self.assertEqual(whatif.exit_price([(100, 104, 99)], 100, 0.03), 103)

    def test_profile_by_strategy_name(self):
        self.assertIn('late1', whatif.profile('가상·급등주 첫 1분 v1'))
        self.assertIn('stop8', whatif.profile('모의·모멘텀 120일/10종목'))
        self.assertEqual(whatif.profile('수동매매'), whatif.DEFAULT)
        self.assertTrue(all(k in whatif.SCENARIOS for _, keys in whatif.PROFILES for k in keys))

    def test_pairs_fifo_and_partial_sells(self):
        t = pd.DataFrame([
            {'day': '20261201', 'hhmm': '0901', 'side': 'BUY', 'code': 'A', 'qty': 10},
            {'day': '20261201', 'hhmm': '0902', 'side': 'BUY', 'code': 'A', 'qty': 5},
            {'day': '20261202', 'hhmm': '1000', 'side': 'SELL', 'code': 'A', 'qty': 12},
        ])
        got = [(b['hhmm'], n) for b, _, n in whatif.pairs(t)]
        self.assertEqual(got, [('0901', 10), ('0902', 2)])

    def test_missing_day_leaves_blank_and_late_buy(self):
        day1 = bars([('0900', 100, 100, 100, 100), ('0901', 100, 100, 99, 99), ('0916', 101, 101, 101, 101.5)])
        got = {('20261201', 'A'): day1, ('20261202', 'A'): None}
        with mock.patch.object(whatif, 'market_days', return_value=['20261201', '20261202']), \
             mock.patch.object(whatif.d, 'bars', side_effect=lambda day, code, root: got[day, code]):
            cache = {}
            self.assertIsNone(whatif.hold_bars(None, 'A', '20261201', '0900', '20261202', '1000', cache))
            self.assertEqual(whatif.late_buy(None, 'A', '20261201', '0900', '20261202', '1000', cache), 101.5)
            self.assertIsNone(whatif.late_buy(None, 'A', '20261201', '0900', '20261201', '0910', cache))   # 15분 뒤가 판 뒤


if __name__ == '__main__':
    unittest.main()
