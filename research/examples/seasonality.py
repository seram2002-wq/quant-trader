"""같은 달 계절성 (Heston & Sadka 2008): 과거 같은 달에 강했던 종목을 그 달에 산다 (54절) — 2026-12-16

    python -m research.examples.seasonality

실행 전 확정:
    점수 : 다음 달(보유할 달)과 같은 달의 과거 수익률 평균, 1 ~ 10년 전 중 있는 것만 (최소 2년)
           월 수익률은 수정 지수(p.idx) 월말 기준. 날짜 t의 '다음 달' = t + 15일이 속한 달 (월 1회 교체, 21거래일 보유)
    판정 : research.evaluate.judge 그대로 (탐색 2012 ~ 2019 코스피 이상, 검증 2020 ~ 2024 코스피 + 5%p, 낙폭 코스피보다 작게)
    보조 : 달마다 점수와 그 달 수익의 순위 상관(IC) 평균과 t (시총 상위 300 안). 논문은 미국 기준 강하고 신흥국은 약함
한계 : 자료가 2010년부터라 2012 ~ 2013년은 과거 같은 달이 2 ~ 3개뿐 (논문은 최대 20년)
"""
import numpy as np
import pandas as pd

from research.data import load_panel
from research.evaluate import SEARCH, VALID, judge

YEARS, MIN_YEARS = 10, 2


def same_month(mret, years=YEARS, min_years=MIN_YEARS):
    """mret: 월 × 종목 수익률 (월말 인덱스). 각 달 M의 점수 = M - 12k (k = 1..years) 평균"""
    lags = [mret.shift(12 * k) for k in range(1, years + 1)]
    n = sum(x.notna().astype(int) for x in lags)
    s = sum(x.fillna(0) for x in lags) / n.replace(0, np.nan)
    return s.where(n >= min_years)


def make_score(p):
    idx = p.idx.ffill()
    mret = idx.resample('ME').last().pct_change(fill_method=None)
    s = same_month(mret)
    month = (p.dates + pd.Timedelta(days=15)).to_period('M').to_timestamp('M')   # 보유할 달의 월말
    return pd.DataFrame(s.reindex(month).to_numpy(), index=p.dates, columns=s.columns)


def monthly_ic(p, score, a, b, size=300):
    idx = p.idx.ffill()
    mret = idx.resample('ME').last().pct_change(fill_method=None)
    mcap = p.mcap.resample('ME').last().shift(1)
    s = same_month(mret)
    ics = []
    for m in mret.loc[a:b].index:
        top = mcap.loc[m].nlargest(size).index
        x, y = s.loc[m, top], mret.loc[m, top]
        ok = x.notna() & y.notna()
        if ok.sum() > 50:
            ics.append(x[ok].rank().corr(y[ok].rank()))
    ics = np.array(ics)
    return ics.mean(), ics.mean() / ics.std(ddof=1) * np.sqrt(len(ics)), len(ics)


def self_check():
    m = pd.date_range('2010-01-31', periods=48, freq='ME')
    r = pd.DataFrame({'a': [0.1 if d.month == 3 else 0.0 for d in m]}, index=m)
    s = same_month(r)
    assert np.isnan(s.loc['2011-03-31', 'a']) and s.loc['2012-03-31', 'a'] == 0.1 and s.loc['2013-04-30', 'a'] == 0.0


def main():
    self_check()
    p = load_panel('2010-01-01')
    score = make_score(p)
    for label, (a, b) in (('탐색', SEARCH), ('검증', VALID)):
        ic, t, n = monthly_ic(p, score, a, b)
        print(f'{label} {a[:4]} ~ {b[:4]}: 월 IC 평균 {ic:+.3f} (t {t:+.1f}, {n}개월)')
    judge(p, score, name='같은 달 계절성 (1 ~ 10년 전 같은 달 평균)', every=21)


if __name__ == '__main__':
    main()
