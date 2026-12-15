"""고른 설정(ML y10 상위 3, 10일 보유)의 해마다 수익 vs 코스피 — 진단만, 설정은 안 바꿈"""
import sys
import numpy as np
import pandas as pd
sys.argv = [sys.argv[0], sys.argv[1]]
from research.examples.surge_ml import fixed
from research.examples.surge_ml.common import load
D = load(sys.argv[1]); dates, kospi = D['dates'], D['kospi']
sc = fixed.SC['ML y10']
for name, per in (('앞', fixed.PERIODS['앞']), ('뒤', fixed.PERIODS['뒤'])):
    fixed.PERIODS['x'] = per
    a, b = per
    days = np.where((dates >= a) & (dates <= b))[0]
    # run()이 곡선을 안 돌려주므로 같은 계산을 한 번 더: stats_of 대신 곡선을 만들기 위해 run 내부를 복사하지 않고 연 단위로 나눠 돌림
for y in range(2014, 2025):
    fixed.PERIODS['y'] = (f'{y}-01-01', f'{y}-12-31')
    s, k, n, m, w = fixed.run(sc, 3, 'y')
    print(f'{y}: 전략 {s["cagr"]:+.1%} (낙폭 {s["mdd"]:.0%}, 거래당 {m:+.2%}) | 코스피 {k["cagr"]:+.1%}')
