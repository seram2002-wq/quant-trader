"""급등주 v1(규칙)·v2(+GPT): 국면, 트리거, 하루 3종목, 매도 규칙, GPT 거르기

    python -m unittest tests.test_surge
"""
import unittest
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest import mock

from strategies import surge


def rows(n=200, close=10000, last=None, vol=1_000_000):
    d0 = date(2026, 3, 2)
    out = [{'date': (d0 + timedelta(days=i)).strftime('%Y%m%d'), 'open': close, 'high': close + 100,
            'low': close - 100, 'close': close, 'volume': vol} for i in range(n)]
    for i, c in enumerate(last or []):                  # 맨 뒤 종가를 바꿈
        out[n - len(last) + i].update(close=c, high=c + 100, low=c - 100)
    return out


def quote(code='000001', price=10500, open_=10100, high=10550, low=10050, volume=1_500_000,
          value=20e9, mcap=1e12, per=10.0, pbr=1.0):
    return {'code': code, 'price': price, 'open': open_, 'high': high, 'low': low, 'volume': volume,
            'value': value, 'mcap': mcap, 'per': per, 'pbr': pbr}


class Base(unittest.TestCase):
    def setUp(self):
        surge.SHARED.update(day=datetime.now().strftime('%Y%m%d'), regime=1, leaders=set(), value_rank={},
                            sector={}, names={}, scan=None, answers={})


class Regime(Base):
    def test_rules(self):
        self.assertEqual(surge.regime_of([1.0] * 130 + [1.0 + 0.02 * i for i in range(1, 11)]), 0)
        self.assertEqual(surge.regime_of([1.0] * 130 + [1.0 - 0.02 * i for i in range(1, 11)]), 4)
        self.assertEqual(surge.regime_of([1.0] * 50), 2)               # 자료 부족


class Buy(Base):
    def test_triggers_and_filters(self):
        s = surge.Surge()
        reason = s.should_buy({'rows': rows()}, quote(mcap=6e11))        # +5%, 거래량 1.5배, 마감 강도 0.9, 회전 3.3%
        for t in ('거래량 급증', '일중 상승률', '마감 강도', '시총 대비 자금'):
            self.assertIn(t, reason)
        self.assertIsNone(s.should_buy({'rows': rows()}, quote(value=5e9)))       # 거래대금 100억 미만
        self.assertIsNone(s.should_buy({'rows': rows()}, quote(mcap=3e11)))       # 시가총액 5000억 미만
        self.assertIsNone(s.should_buy({'rows': rows()}, quote(price=11800, high=11800)))   # +18%

    def test_contrarian_only_in_weak_market(self):
        s = surge.Surge()
        info = {'rows': rows(last=[14000] * 100)}                         # 52주 고점 14000, 지금 10100 → -28%
        q = quote(price=10100, open_=10050, high=10200, low=10000, volume=900_000, value=20e9, mcap=1e13)
        surge.SHARED['value_rank'] = {'000001': 5}
        info['rows'][-1]['close'] = 10000
        self.assertIsNone(s.should_buy(info, q))
        surge.SHARED['regime'] = 3
        self.assertIn('역발상 가치', s.should_buy(info, q))

    def test_targets_keep_holdings_and_add_three(self):
        s = surge.Surge()
        s.log = lambda *a: None
        cands = []
        for i in range(5):
            q = quote(code=f'00000{i}', price=10300 + 50 * i, high=10300 + 50 * i)
            info = {'rows': rows(), 'name': f'종목{i}'}
            cands.append((q['code'], info, q, s.should_buy(info, q)))
        surge.SHARED['scan'] = cands                                       # 조회 없이 같은 날 후보
        held = {'000004': {'name': '종목4'}, '999999': {'name': '보유'}}
        targets, report = s.targets(None, held, 10)
        codes = [t['code'] for t in targets]
        self.assertEqual(codes[:2], ['000004', '999999'])                  # 보유는 그대로 (팔지 않음)
        self.assertEqual(len(codes), 5)                                    # 새로 3종목, 보유 종목은 다시 안 삼
        self.assertIn('매수', report)
        self.assertEqual(len(s.targets(None, held, 3)[0]), 3)              # 빈자리 1개면 1종목만


class Sell(Base):
    def pos(self, avg=10000, high=None, day='2026-11-20 15:01:00'):
        return {'avg_price': avg, 'qty': 10, 'high': high or avg, 'time': day}

    def test_stop_any_time_but_others_only_from_1505(self):
        s = surge.Surge()
        info = {'rows': rows()}
        self.assertIn('손절', s.should_sell(info, self.pos(), quote(price=9300), now=datetime(2026, 11, 30, 9, 30)))
        self.assertIsNone(s.should_sell(info, self.pos(high=11000), quote(price=10100), now=datetime(2026, 11, 30, 14, 0)))
        self.assertIsNone(s.should_sell(info, self.pos(high=11000), quote(price=10100),
                                        now=datetime(2026, 11, 30, 15, 6)))        # 상승: 11000 × 0.92 × 0.995 = 10070
        self.assertIn('트레일링', s.should_sell(info, self.pos(high=11000), quote(price=10050),
                                              now=datetime(2026, 11, 30, 15, 6)))
        surge.SHARED['regime'] = 3                                          # 횡보·약세: 0.95 → 10398
        self.assertIn('트레일링', s.should_sell(info, self.pos(high=11000), quote(price=10300),
                                              now=datetime(2026, 11, 30, 15, 6)))

    def test_no_rule_sell_on_buy_day(self):
        s = surge.Surge()
        self.assertIsNone(s.should_sell({'rows': rows()}, self.pos(high=11000, day='2026-11-30 15:01:00'),
                                        quote(price=9800), now=datetime(2026, 11, 30, 15, 6)))

    def test_ma50_when_losing(self):
        s = surge.Surge()
        info = {'rows': rows(last=[10200] * 60)}                           # 50일선 ≈ 10200, 매수가 10200
        d = info['rows'][-5]['date']
        p = self.pos(avg=10200, day=f'{d[:4]}-{d[4:6]}-{d[6:]} 15:01:00')
        self.assertIn('50일선', s.should_sell(info, p, quote(price=9900, volume=500_000),
                                             now=datetime(2026, 11, 30, 15, 6)))

    def test_trend_weakness(self):
        s = surge.Surge()
        r = rows()
        r[-3]['close'], r[-2]['close'], r[-1]['close'] = 10000, 9950, 9900   # 매수일(-3) 뒤 하락
        buy_day = r[-3]['date']
        p = self.pos(avg=9700, day=f'{buy_day[:4]}-{buy_day[4:6]}-{buy_day[6:]} 15:01:00')
        why = s.should_sell({'rows': r}, p, quote(price=9850, volume=1_200_000), now=datetime(2026, 11, 30, 15, 6))
        self.assertIn('추세 약화', why)


class Gpt(Base):
    def test_gpt_filters_by_score(self):
        s = surge.SurgeGpt()
        s.log = lambda *a: None
        cands = []
        for i in range(3):
            q = quote(code=f'00000{i}', price=10300 + 50 * i, high=10300 + 50 * i)
            info = {'rows': rows(), 'name': f'종목{i}'}
            cands.append((q['code'], info, q, s.should_buy(info, q)))
        surge.SHARED['scan'] = cands
        answers = {'000000': (True, 7), '000001': (True, 3), '000002': (False, 9)}

        def fake_ask(system, user, schema, name, tag, limit, timeout, extra):
            enter, score = answers[extra['code']]
            return {'enter': enter, 'score': score, 'rationale': '근거', 'risks': '', 'valuation': '', 'sector_view': ''}

        client = SimpleNamespace(get_ohlc=lambda code: [])
        with mock.patch('trader.gpt.ask', side_effect=fake_ask) as ask,                 mock.patch.object(surge, 'recent_news', return_value=[]),                 mock.patch.object(surge, 'recent_disclosures', return_value=[]):
            targets, report = s.targets(client, {}, 10)
        self.assertEqual([t['code'] for t in targets], ['000000'])         # 3점(최소 4 미만)·미진입은 거름
        self.assertIn('GPT 7점', targets[0]['reason'])
        self.assertEqual(ask.call_count, 3)                                # 남은 자리 3 + 2, 후보 3개뿐
        v3 = surge.SurgeReentry()
        v3.log = lambda *a: None
        v3.load = lambda: {'watches': [], 'stops': {}}
        v3.save = lambda st: None
        with mock.patch('trader.gpt.ask', side_effect=fake_ask) as ask:
            self.assertEqual([t['code'] for t in v3.targets(client, {}, 10)[0]], ['000000'])
        self.assertEqual(ask.call_count, 0)                                # v2가 물은 답을 그대로 씀

    def test_gpt_failure_buys_nothing(self):
        s = surge.SurgeGpt()
        s.log = lambda *a: None
        q = quote()
        info = {'rows': rows(), 'name': '종목'}
        surge.SHARED['scan'] = [(q['code'], info, q, s.should_buy(info, q))]
        with mock.patch('trader.gpt.ask', side_effect=RuntimeError('상한')),                 mock.patch.object(surge, 'recent_news', return_value=[]),                 mock.patch.object(surge, 'recent_disclosures', return_value=[]):
            self.assertEqual(s.targets(SimpleNamespace(get_ohlc=lambda c: []), {}, 10)[0], [])


if __name__ == '__main__':
    unittest.main()
