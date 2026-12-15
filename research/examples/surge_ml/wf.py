"""ML 순위로 급등주 백테스트 (매년 다시 학습, 그 해 전까지 자료만, 라벨 기간만큼 끝을 잘라 냄)
선택 규칙 (실행 전 확정): 설정마다 2014~2019 결과만 보고 연 수익이 가장 높은 설정 하나를 고름 → 그 설정 하나로 2020~2024 판정
판정: research.evaluate.passes (2014~2019 ≥ 코스피, 2020~2024 ≥ 코스피 + 5%p, 두 구간 낙폭 < 코스피)"""
import sys
import numpy as np
import pandas as pd
import lightgbm as lgb
from research.examples.surge_ml.common import F, load
from research.engine import stats_of
from research.evaluate import passes
from research.examples.surge_prism import simulate

D = load(sys.argv[1])
r, d, dates, kospi = D['rows'], D['d'], D['dates'], D['kospi']
PERIODS = {'앞': ('2014-01-01', '2019-12-31'), '뒤': ('2020-01-01', '2024-12-31')}
CONFIGS = [(y, q, cap) for y in ('y5', 'y10') for q in (None, 0.7) for cap in ('P', 'S')]


def scores(y):
    out = np.full(d['comp'].shape, np.nan)
    hist = []
    for year in range(2013, 2025):
        start = pd.Timestamp(f'{year}-01-01')
        cut = dates[max(dates.searchsorted(start) - 25, 0)]          # 라벨이 그 해로 넘어가지 않게 끝 25거래일 버림
        tr = r[(r.day < cut)].dropna(subset=[y])
        te = r[(r.day >= start) & (r.day < f'{year + 1}-01-01')]
        yr = tr.groupby('day')[y].rank(pct=True) - 0.5
        m = lgb.LGBMRegressor(n_estimators=300, learning_rate=0.03, num_leaves=15, min_child_samples=400,
                              subsample=0.8, subsample_freq=1, colsample_bytree=0.8, verbose=-1, random_state=0).fit(tr[F], yr)
        s = m.predict(te[F])
        out[te['t'].to_numpy(), te['c'].to_numpy()] = s
        hist.append(pd.Series(m.predict(tr[F].iloc[-20000:]))) if len(tr) else None
    return out


def run(score, q, cap, period):
    d2 = dict(d)
    sc = score.copy()
    if q is not None:                                                   # 그날 후보 중이 아니라 절대 점수 문턱 (안 살 수도 있게)
        valid = sc[~np.isnan(sc)]
        sc[sc < np.quantile(valid, q)] = np.nan
    d2['comp'] = sc
    a, b = PERIODS[period]
    days = np.where((dates >= a) & (dates <= b))[0]
    curve, trades = simulate(days, d2, 'A', cap)
    s, k = stats_of(pd.Series(curve, index=dates[days])), stats_of(kospi.iloc[days])
    rr = np.array([x[0] for x in trades]) if trades else np.zeros(1)
    return s, k, len(trades), rr.mean(), (rr > 0).mean()


cache = {y: scores(y) for y in ('y5', 'y10')}
res = []
print('설정 (목표, 문턱, 국면 상한) | 2014~2019 연 / 낙폭 / 거래 / 거래당')
for y, q, cap in CONFIGS:
    s, k, n, m, w = run(cache[y], q, cap, '앞')
    res.append(((y, q, cap), s['cagr']))
    print(f'  {y} {q} {cap} | {s["cagr"]:+.1%} / {s["mdd"]:.0%} / {n} / {m:+.2%} 승 {w:.0%}   (코스피 {k["cagr"]:+.1%} / {k["mdd"]:.0%})')
best = max(res, key=lambda x: x[1])[0]
print(f'\n고른 설정: {best}')
ok = []
for per, extra in (('앞', 0.0), ('뒤', 0.05)):
    s, k, n, m, w = run(cache[best[0]], best[1], best[2], per)
    ok.append(passes(s, k, extra))
    print(f'  {PERIODS[per][0][:4]}~{PERIODS[per][1][:4]}: 연 {s["cagr"]:+.1%}, 낙폭 {s["mdd"]:.0%}, 샤프 {s["sharpe"]:.2f}, 거래 {n}, 거래당 {m:+.2%}, 승률 {w:.0%}'
          f' | 코스피 연 {k["cagr"]:+.1%}, 낙폭 {k["mdd"]:.0%} | 통과 {"예" if ok[-1] else "아니요"}')
print(f'판정: {"통과" if all(ok) else "탈락"}')
np.save(sys.argv[1].replace('data.pkl', f'score_{best[0]}.npy'), cache[best[0]])
