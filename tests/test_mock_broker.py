"""모의 장부 여러 개가 한 계좌를 나눠 쓸 때: 다른 장부 종목은 "이 전략이 사지 않은 종목" 경고에서 빠지는지

    python -m unittest tests.test_mock_broker
"""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from trader.mock_broker import MockBroker


class Peers(unittest.TestCase):
    def test_peer_holding_is_not_warned(self):
        sent = []
        client = SimpleNamespace(get_balance=lambda: {'069500': {'name': 'KODEX 200', 'qty': 114},
                                                      '005930': {'name': '삼성전자', 'qty': 3}})
        note = SimpleNamespace(send=sent.append)
        with mock.patch('trader.paper_broker.DATA_ROOT', Path(tempfile.mkdtemp())):
            reversal = MockBroker('mock_a', 10_000_000, 'v1', client, note)
            overnight = MockBroker('mock_b', 10_000_000, 'v2', client, note)
            overnight.positions['069500'] = {'qty': 114, 'avg_price': 83030, 'cost': 9_465_420, 'name': 'KODEX 200'}
            reversal.peers = [overnight]
            reversal.start_day('20261203')
        self.assertEqual(len(sent), 1)
        self.assertIn('삼성전자', sent[0])
        self.assertNotIn('KODEX 200', sent[0])


if __name__ == '__main__':
    unittest.main()
