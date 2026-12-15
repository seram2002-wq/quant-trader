"""후보(트리거에 걸린 종목·날짜) 단위 자료 만들기 — 저장은 scratchpad에만. 2025년 이후는 안 불러옴"""
import pickle
import sys

import numpy as np
import pandas as pd

import research.examples.surge_prism as sp
from research.data import load_panel
from research.evaluate import VALID
from research.examples.surge_leader_dispersion import dispersion

OUT = sys.argv[1]


class Grab:                                   # build() 안의 np.stack을 가로채 트리거별 점수표를 얻음
    got = None

    def __getattr__(self, k):
        return getattr(np, k)

    def stack(self, arrs, *a, **kw):
        Grab.got = arrs
        return np.stack(arrs, *a, **kw)


sp.np = Grab()
p = load_panel('2011-01-01', VALID[1])
d = sp.build(p)
sp.np = np
trig = np.stack(Grab.got)                       # 트리거 × 날짜 × 종목 (점수, 없으면 NaN)
assert trig.shape[0] == 8

dates, codes = p.dates, p.codes
C = pd.DataFrame(d['C'], index=dates, columns=codes)
O = pd.DataFrame(d['O'], index=dates, columns=codes)
V = pd.DataFrame(d['V'], index=dates, columns=codes)
H = pd.DataFrame(d['H'], index=dates, columns=codes)
L = pd.DataFrame(d['L'], index=dates, columns=codes)
kvol = p.kospi.pct_change().rolling(20).std()
k20 = p.kospi / p.kospi.shift(20) - 1
disp = dispersion(p)
feats = {
    'chg': p.ret, 'gap': O / C.shift(1) - 1, 'lvr': np.log((V / V.shift(1)).clip(0.05, 50)),
    'vr20': np.log((V / V.rolling(20, min_periods=15).mean().shift(1)).clip(0.05, 50)),
    'lmcap': np.log(p.mcap), 'lamt': np.log(p.amount.clip(lower=1)), 'turn': p.amount / p.mcap,
    'r5': C / C.shift(5) - 1, 'r20': C / C.shift(20) - 1, 'r60': C / C.shift(60) - 1, 'r120': C / C.shift(120) - 1,
    'ext': pd.DataFrame(d['ext'], index=dates, columns=codes),
    'dd250': C / C.rolling(250, min_periods=200).max() - 1,
    'cs': (C - L) / (H - L).where(H > L), 'body': (C - O) / O,
    'vol20': p.ret.rolling(20, min_periods=15).std(),
    'ma50d': C / C.rolling(50, min_periods=50).mean() - 1,
}
fwd = {h: C.shift(-h) / C - 1 for h in (1, 5, 10, 20)}

mask = ~np.isnan(trig).all(axis=0)
ti, ci = np.where(mask)
rows = pd.DataFrame({'t': ti, 'c': ci, 'day': dates[ti], 'code': codes[ci]})
for k, w in feats.items():
    rows[k] = w.to_numpy()[ti, ci]
for h, w in fwd.items():
    rows[f'y{h}'] = w.to_numpy()[ti, ci]
for i, name in enumerate(sp.TRIGGERS):
    rows[f'trg{i}'] = trig[i][ti, ci]                # 트리거 점수 (걸리지 않으면 NaN)
    rows[f'on{i}'] = (~np.isnan(trig[i][ti, ci])).astype(np.int8)
rows['n_trig'] = rows[[f'on{i}' for i in range(8)]].sum(axis=1)
rows['comp'] = d['comp'][ti, ci]
rows['regime'] = d['reg'][ti]
rows['kvol'] = kvol.to_numpy()[ti]
rows['k20'] = k20.to_numpy()[ti]
rows['disp'] = disp.to_numpy()[ti]
rows = rows.replace([np.inf, -np.inf], np.nan)
print(rows.shape, rows['day'].min(), rows['day'].max())
print(rows.groupby(rows['day'].dt.year).size().to_dict())
with open(OUT, 'wb') as f:
    pickle.dump({'rows': rows, 'd': d, 'dates': dates, 'codes': codes, 'kospi': p.kospi}, f)
