import pickle
import sys

import numpy as np
import pandas as pd

KR = ['강한 상승', '보통 상승', '횡보', '보통 하락', '강한 하락']
F = ['chg', 'gap', 'lvr', 'vr20', 'lmcap', 'lamt', 'turn', 'r5', 'r20', 'r60', 'r120', 'ext', 'dd250', 'cs', 'body',
     'vol20', 'ma50d', 'n_trig', 'comp', 'regime', 'kvol', 'k20', 'disp'] + [f'on{i}' for i in range(8)]


def load(path):
    with open(path, 'rb') as f:
        return pickle.load(f)


def daily_ic(df, score, y):
    """날짜별 순위 상관의 평균과 t (날짜 단위라 같은 날 후보끼리 묶임 문제가 없음)"""
    g = df.assign(_s=score).groupby('day')
    ic = g.apply(lambda x: x['_s'].corr(x[y], 'spearman') if len(x) >= 5 else np.nan, include_groups=False).dropna()
    return ic.mean(), ic.mean() / ic.std() * np.sqrt(len(ic)), len(ic)
