"""개인 페이지 자료: 장부 성적, 그날 매매, v3 후보, docs 표의 설명

    python -m unittest tests.test_personal
"""
import json
import tempfile
import unittest
from pathlib import Path

from tools import personal

TRADES = '''time,side,code,name,qty,price,amount,fee,tax,profit,reason,version
2026-11-26 14:31:00,BUY,000660,SK하이닉스,2,1000.0,2000,0,0,,"시가 대비 -3%",v1
2026-11-26 15:15:00,SELL,000660,SK하이닉스,2,1100.0,2200,0,0,200,15:15 일괄 매도,v1
2026-11-27 14:31:00,BUY,005930,삼성전자,10,500.0,5000,0,0,,"시가 대비 -2%",v1
2026-11-27 15:15:00,SELL,005930,삼성전자,10,450.0,4500,0,0,-500,15:15 일괄 매도,v1
'''
DOC = '''| 전략 | 버전 | 장부 | 계좌 | 바꾼 것 | 시작 | 판정 |
|---|---|---|---|---|---|---|
| 장 마감 반전 | v1 | `paper_close_reversal` | 가상 | 기본 규칙 | 11-18 | 기준 |
'''
DECISIONS = '''time,code,name,sector,price,open,high,low,r_open,r_prev,peers,peer_mean,spread,passed,why
14:32:42,030200,KT,통신,44650,45900,45950,44400,-0.027,-0.027,015760,0.018,-0.045,0,업종 대비 -4.6%
14:34:44,030200,KT,통신,44600,45900,45950,44400,-0.028,-0.028,015760,0.018,-0.046,0,업종 대비 -4.6%
14:32:42,033780,KT&G,소비재,176200,180500,180500,175800,-0.024,-0.018,278470,-0.002,-0.016,1,업종 대비 -1.6%
'''


class Personal(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        book = self.tmp / 'paper_close_reversal'
        book.mkdir()
        (book / 'trades.csv').write_text(TRADES, encoding='utf-8')
        (book / 'state.json').write_text(json.dumps(
            {'cash': 9_000_000, 'positions': {'005380': {'name': '현대차', 'qty': 4, 'avg_price': 250_000}}}),
            encoding='utf-8')
        dec = self.tmp / personal.V3 / 'decisions'
        dec.mkdir(parents=True)
        (dec / '20261127.csv').write_text(DECISIONS, encoding='utf-8')
        self.doc = self.tmp / 'versions.md'
        self.doc.write_text(DOC, encoding='utf-8')
        self.specs = [{'strategy': 'close_reversal.CloseReversal', 'account': 'paper', 'capital': 10_000_000}]

    def test_latest_day_books_and_candidates(self):
        d = personal.data(root=self.tmp, strategies=self.specs, doc=self.doc)
        self.assertEqual(d['day'], '20261127')
        self.assertEqual(d['days'], ['20261127', '20261126'])
        b = d['books'][0]
        self.assertEqual(b['equity'], 10_000_000)            # 현금 900만 + 4주 × 25만
        self.assertEqual((b['closed'], b['wins'], b['realized'], b['day_realized']), (2, 1, -300, -500))
        self.assertEqual([t['side'] for t in b['trades']], ['BUY', 'SELL'])
        self.assertEqual(b['desc'], '기본 규칙')
        self.assertEqual([c['code'] for c in d['candidates']], ['030200', '033780'])   # KT는 마지막 판단 하나
        self.assertEqual(d['candidates'][0]['hhmm'], '14:34')

    def test_other_day_has_no_candidates(self):
        d = personal.data('20261126', root=self.tmp, strategies=self.specs, doc=self.doc)
        self.assertEqual(d['books'][0]['day_realized'], 200)
        self.assertEqual(d['candidates'], [])


if __name__ == '__main__':
    unittest.main()
