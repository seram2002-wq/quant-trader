"""모멘텀 MAX: 순위표로 보유·교체 고르기"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from strategies import momentum_max as mm


def table(n):
    return [{'code': f'{i:06d}', 'name': f'종목{i}', 'sector': '기타', 'rank': i, 'score': 1 - i / 100} for i in range(1, n + 1)]


class FakeClient:
    def get_price(self, code):
        return {'status': '51' if code == '000002' else '55', 'warn': '00'}


class ChooseTest(unittest.TestCase):
    def test_keep_within_hold_rank_and_fill(self):
        held = {'000035': {}, '000045': {}}          # 35위는 남고 45위는 팖
        keep = mm.choose(table(60), held, n=20, hold=40)
        self.assertEqual(len(keep), 20)
        self.assertIn('000035', keep)
        self.assertNotIn('000045', keep)
        self.assertEqual(keep[1:], [f'{i:06d}' for i in range(1, 20)])

    def test_targets_skip_bad_status_and_keep_without_picks(self):
        with tempfile.TemporaryDirectory() as d:
            picks = Path(d) / 'picks.json'
            with mock.patch.object(mm, 'PICKS', picks):
                s = mm.MomentumMax()
                chosen, report = s.targets(FakeClient(), {'000099': {'name': 'x'}}, 20)
                self.assertEqual([x['code'] for x in chosen], ['000099'])      # 순위표 없으면 그대로
                picks.write_text(json.dumps({'base': '2026-12-15', 'table': table(60)}), encoding='utf-8')
                chosen, report = s.targets(FakeClient(), {}, 20)
        codes = [x['code'] for x in chosen]
        self.assertNotIn('000002', codes)                                     # 관리종목은 안 삼
        self.assertEqual(len(codes), 19)
        self.assertIn('종목2(종목 상태 51/00)', report)


if __name__ == '__main__':
    unittest.main()
