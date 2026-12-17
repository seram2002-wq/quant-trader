"""조용한 전략: 시작·판단 보고·마감 정리는 로그만, 매시 잔고는 크게 움직일 때만 슬랙

    python -m unittest tests.test_quiet_slack
"""
import unittest
from types import SimpleNamespace

import run


def runner(quiet, move, equities):
    r = run.Runner.__new__(run.Runner)
    r.sent, r.logged = [], []
    r.note = SimpleNamespace(send=r.sent.append, log=r.logged.append)
    r.strategy = SimpleNamespace(quiet=quiet, report_move=move)
    r.spec = {'capital': 10_000_000}
    it = iter(equities)
    r.broker = SimpleNamespace(equity=lambda prices: next(it), summary=lambda prices: 'S',
                               state={'today': {'start_equity': 10_000_000}})
    r.prices, r.reported_equity = {}, None
    return r


class QuietSlack(unittest.TestCase):
    def test_say(self):
        r = runner(True, 0.02, [])
        r.say('시작')
        self.assertEqual((r.sent, r.logged), ([], ['시작']))
        r = runner(False, 0, [])
        r.say('시작')
        self.assertEqual(r.sent, ['시작'])

    def test_hourly_only_on_big_move(self):
        r = runner(True, 0.02, [10_150_000, 10_210_000, 10_300_000, 9_990_000])
        for _ in range(4):
            r.report_hourly()
        self.assertEqual(len(r.sent), 2)                    # +21만 (첫 알림), 그 뒤 -22만 (10,210,000 대비)
        self.assertEqual(len(r.logged), 2)

    def test_never_and_always(self):
        r = runner(True, None, [20_000_000])
        r.report_hourly()
        self.assertEqual(r.sent, [])
        r = runner(False, 0, [10_000_000, 10_000_001])
        r.report_hourly(); r.report_hourly()
        self.assertEqual(len(r.sent), 2)


if __name__ == '__main__':
    unittest.main()
