"""웹 전광판의 하루 손익 곡선: 실현 + 평가, 전날부터 들고 온 종목

    python -m unittest tests.test_dashboard
"""
import unittest

import pandas as pd

from tools.dashboard import day_pnl


def row(day, hhmm, side, code, qty, amount, fee, profit=None):
    return {'day': day, 'hhmm': hhmm, 'side': side, 'code': code, 'qty': qty, 'amount': amount, 'fee': fee,
            'profit': profit}


class DayPnl(unittest.TestCase):
    def test_carried_bought_and_sold(self):
        t = pd.DataFrame([
            row('20261124', '1518', 'BUY', 'E', 10, 1000, 0),                 # 어제 산 ETF (10주, 100원)
            row('20261125', '0900', 'SELL', 'E', 10, 1100, 0, 100),           # 오늘 9:00 팔아 +100
            row('20261125', '0901', 'BUY', 'A', 2, 200, 0),                   # 오늘 산 종목 (2주, 100원)
        ])
        closes = {'E': pd.Series({'0859': 105}), 'A': pd.Series({'0900': 100, '0901': 100, '0902': 130})}
        self.assertEqual(day_pnl(t, '20261125', closes),
                         [('0859', 50), ('0900', 100), ('0901', 100), ('0902', 160)])

    def test_carried_from_yesterday_close(self):
        t = pd.DataFrame([
            row('20261124', '1518', 'BUY', 'E', 10, 1000, 0),                 # 어제 100원에 삼, 어제 종가 104
            row('20261125', '0900', 'SELL', 'E', 10, 1100, 0, 100),           # 매입가 기준 +100 → 어제 종가 기준 +60
            row('20261125', '0901', 'BUY', 'A', 2, 200, 0),
        ])
        closes = {'E': pd.Series({'0859': 105}), 'A': pd.Series({'0900': 100, '0901': 100, '0902': 130})}
        self.assertEqual(day_pnl(t, '20261125', closes, {'E': 104}),
                         [('0859', 10), ('0900', 60), ('0901', 60), ('0902', 120)])

    def test_held_at_open(self):
        from tools.dashboard import held_at_open
        t = pd.DataFrame([dict(row('20261126', '1454', 'BUY', 'S', 43, 7_497_100, 0), name='삼성전자'),
                          dict(row('20261126', '1500', 'BUY', 'X', 1, 100, 0), name='엑스'),
                          dict(row('20261126', '1510', 'SELL', 'X', 1, 110, 0, 10), name='엑스')])
        self.assertEqual(held_at_open(t, '20261127'), {'S': (43, 7_497_100, '삼성전자')})     # 판 종목은 빠짐

    def test_book_without_trades_file(self):
        from pathlib import Path
        from tools.dashboard import trades
        t = trades('없는_장부', Path('no_such_root'))
        self.assertEqual(day_pnl(t, '20261125', {}), [])                # 칸이 있어 계산이 깨지지 않음


if __name__ == '__main__':
    unittest.main()
