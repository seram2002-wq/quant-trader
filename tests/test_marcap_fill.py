"""marcap 저장소가 사라진 뒤 거래소 자료로 빠진 날 채우기"""
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import pandas as pd

from trader import marcap


def fake_fetch(day, market):
    if day == '20261203':                                  # 휴장일 흉내
        return pd.DataFrame()
    code = '005930' if market == 'KOSPI' else '035720'
    return pd.DataFrame({'시가': [100], '고가': [110], '저가': [90], '종가': [105], '거래량': [10],
                         '거래대금': [1050], '등락률': [5.0], '시가총액': [1e12]}, index=pd.Index([code], name='티커'))


class FillTest(unittest.TestCase):
    def test_fill_appends_missing_days(self):
        with tempfile.TemporaryDirectory() as d:
            old = pd.DataFrame({'Date': pd.to_datetime(['2026-12-01']), 'Code': ['005930'], 'Name': ['삼성전자'],
                                'Dept': [None], 'Market': ['KOSPI'], 'Close': [100.0], 'ChangesRatio': [1.0],
                                'Open': [99.0], 'Volume': [5.0], 'Amount': [500.0], 'Marcap': [1e12]})
            with mock.patch.object(marcap, 'DATA_DIR', Path(d)):
                old.to_parquet(marcap.path_of(2026), index=False)
                n = marcap.fill_from_krx(2026, log=lambda *_: None, fetch=fake_fetch, today=date(2026, 12, 5))
                df = pd.read_parquet(marcap.path_of(2026))
        self.assertEqual(n, 2)                              # 12-02, 12-04 (12-03 휴장, 12-05 오늘은 안 받음)
        self.assertEqual(sorted(df['Date'].dt.day.unique()), [1, 2, 4])
        sam = df[(df.Code == '005930') & (df.Date == '2026-12-02')].iloc[0]
        self.assertEqual((sam['Name'], sam['Market'], sam['ChangesRatio']), ('삼성전자', 'KOSPI', 5.0))
        self.assertTrue(marcap.eligible(df[df.Date == '2026-12-02']).all())


if __name__ == '__main__':
    unittest.main()
