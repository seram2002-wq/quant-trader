"""비선형 효과: 선형(릿지) vs LightGBM, 2012~2019로 맞추고 2020~2024에서 날짜별 순위 상관 비교 + 두 특징 교차표"""
import sys
import numpy as np
import pandas as pd
import lightgbm as lgb
from sklearn.linear_model import Ridge
from research.examples.surge_ml.common import F, KR, daily_ic, load

r = load(sys.argv[1])['rows']
Y = 'y5'
r = r.dropna(subset=[Y])
tr = r[(r.day >= '2012-01-01') & (r.day <= '2019-12-31')]
te = r[(r.day >= '2020-01-01') & (r.day <= '2024-12-31')]
# 목표를 날짜별 순위로 (시장 전체 등락을 빼고 '그날 후보 중 누가 나았나'만)
ytr = tr.groupby('day')[Y].rank(pct=True) - 0.5
mu, sd = tr[F].mean(), tr[F].std().replace(0, 1)
lin = Ridge(alpha=10).fit(((tr[F] - mu) / sd).fillna(0), ytr)
s_lin = lin.predict(((te[F] - mu) / sd).fillna(0))
gbm = lgb.LGBMRegressor(n_estimators=300, learning_rate=0.03, num_leaves=15, min_child_samples=400,
                        subsample=0.8, subsample_freq=1, colsample_bytree=0.8, verbose=-1, random_state=0)
gbm.fit(tr[F], ytr)
s_gbm = gbm.predict(te[F])
for name, s in (('선형(릿지)', s_lin), ('LightGBM', s_gbm)):
    m, t, n = daily_ic(te, s, Y)
    print(f'{name:<10} 2020~2024 날짜별 순위 상관 {m:+.4f} (t {t:.1f}, {n}일)')
m, t, n = daily_ic(te, te['comp'], Y)
print(f'{"규칙 점수":<10} 2020~2024 날짜별 순위 상관 {m:+.4f} (t {t:.1f}, {n}일)')
imp = pd.Series(gbm.booster_.feature_importance('gain'), F).sort_values(ascending=False)
print('LightGBM 중요도 상위:', ', '.join(f'{k} {v / imp.sum():.0%}' for k, v in imp.head(8).items()))

print(f'\n교차표 (y5 비용 전 평균, 탐색 / 검증)')
for name, frame in (('탐색', tr), ('검증', te)):
    x = frame.assign(rg=frame['regime'].map(dict(enumerate(KR))),
                     mc=pd.qcut(frame['lmcap'], 3, labels=['소', '중', '대']),
                     r60q=pd.qcut(frame['r60'], 3, labels=['약', '중', '강']))
    print(f' [{name}] 국면 × 시총')
    print(x.pivot_table(Y, 'rg', 'mc', 'mean', observed=True).map(lambda v: f'{v:+.2%}').to_string())
    print(f' [{name}] 국면 × 60일 수익률')
    print(x.pivot_table(Y, 'rg', 'r60q', 'mean', observed=True).map(lambda v: f'{v:+.2%}').to_string())
