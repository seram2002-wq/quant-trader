"""월 단위 LightGBM 종목 고르기 (Gu·Kelly·Xiu 2020 방식을 한국 일봉으로 줄여서) — 2026-12-15

    $env:PYTHONPATH = "<scikit-learn·LightGBM 설치 폴더>"   (requirements에 없음, research/examples/surge_ml/__init__.py 참고)
    python -m research.examples.monthly_lgbm

왜: 34절에서 LightGBM이 순위는 맞혔지만(순위 상관 +0.085) 10일마다 갈아타는 비용(왕복 0.33%)을 못 넘음.
    학계에서 머신러닝 효과가 가장 확실한 설정은 월 단위 예측·리밸런싱 (거래가 1/2 이하).
자료: marcap 일봉 + 거래소 월말 PER·PBR·배당, 2010 ~ 2024 (2025년 이후는 안 불러옴)

규칙 (실행 전 확정, 결과를 보고 바꾸지 않음)
    학습 표본 : 21거래일마다(겹치지 않게) 시가총액 상위 300 보통주
    특징 17개 : 수익률 5·21·63·126일, 12-1 모멘텀, 변동성 21·63일과 그 비, 21일 최대 일간 수익,
                거래대금 ÷ 시총, 시총(로그), 20일 거래대금(로그), 252일 고점 대비, 20·60일선 대비, 비유동성(|수익| ÷ 거래대금),
                PBR, 이익수익률(1/PER), 배당수익률
    목표      : 다음 21거래일 수익률의 그날 순위 (시장 전체 등락을 뺀 상대 순위)
    학습      : 매년 1월에 그 전 자료로 다시 학습, 끝 21거래일은 버림 (목표 기간이 겹치지 않게). 설정값은 34절과 같은 고정값 하나
    매매·판정 : research.evaluate.judge 그대로 (README 채택 기준)
                월 1회 교체, 점수는 2거래일 늦춰 씀, 종목 범위 시총 상위 150·200·300 × 20·30종목 6개 설정의 중앙값,
                탐색 2012~2019 ≥ 코스피, 검증 2020~2024 ≥ 코스피 + 5%p, 두 구간 낙폭 < 코스피. 비용은 가상 장부와 같음
참고만: 12-1 모멘텀 하나만 쓴 점수를 같은 판정으로
"""
import lightgbm as lgb
import numpy as np
import pandas as pd

from research.data import load_panel
from research.evaluate import VALID, judge
from research.factors import momentum

UNIV, H = 300, 21
PARAMS = dict(n_estimators=300, learning_rate=0.03, num_leaves=15, min_child_samples=200,
              subsample=0.8, subsample_freq=1, colsample_bytree=0.8, verbose=-1, random_state=0)


def features(p):
    I, r = p.idx, p.ret
    vol21 = r.rolling(21, min_periods=15).std()
    vol63 = r.rolling(63, min_periods=40).std()
    amt20 = p.amount.rolling(20, min_periods=15).mean()
    f = {'r5': I / I.shift(5) - 1, 'r21': I / I.shift(21) - 1, 'r63': I / I.shift(63) - 1, 'r126': I / I.shift(126) - 1,
         'mom12_1': momentum(p), 'vol21': vol21, 'vol63': vol63, 'vratio': vol21 / vol63,
         'max21': r.rolling(21, min_periods=15).max(), 'turn': amt20 / p.mcap, 'lmcap': np.log(p.mcap),
         'lamt': np.log(amt20.clip(lower=1)), 'dd252': I / I.rolling(252, min_periods=200).max() - 1,
         'ma20': I / I.rolling(20).mean() - 1, 'ma60': I / I.rolling(60).mean() - 1,
         'illiq': (r.abs() / p.amount.where(p.amount > 0)).rolling(21, min_periods=15).mean() * 1e9}
    p.add_krx()
    if p.krx.get('pbr') is not None:
        f['pbr'] = p.krx['pbr'].where(p.krx['pbr'] > 0)
        f['ey'] = 1 / p.krx['per'].where(p.krx['per'] > 0)
        f['div'] = p.krx['div']
    return {k: v.astype('float32') for k, v in f.items()}


def score_of(p, f):
    univ = p.mcap.where(p.eligible).rank(axis=1, ascending=False) <= UNIV
    fwd = p.idx.shift(-H) / p.idx - 1
    target = fwd.where(univ).rank(axis=1, pct=True) - 0.5
    names = list(f)
    sample_days = p.dates[np.arange(260, len(p.dates), H)]                 # 1년 뒤부터 (특징이 찰 때까지)

    def table(days, mask):
        m = mask.loc[days].stack()
        idx = m[m].index
        X = pd.DataFrame({k: f[k].loc[days].stack(future_stack=True).reindex(idx).to_numpy() for k in names}, index=idx)
        return X

    score = pd.DataFrame(np.nan, index=p.dates, columns=p.codes, dtype='float32')
    pred_mask = p.mcap.where(p.eligible).rank(axis=1, ascending=False) <= 400     # 판정 범위(최대 300)보다 넉넉히
    for year in range(2012, 2025):
        start = p.dates[p.dates.searchsorted(pd.Timestamp(f'{year}-01-01'))]
        cut = p.dates[p.dates.searchsorted(start) - H]                     # 목표가 start를 넘지 않는 마지막 날
        tr_days = sample_days[sample_days < cut]
        X = table(tr_days, univ)
        y = target.loc[tr_days].stack(future_stack=True).reindex(X.index).to_numpy()
        ok = ~np.isnan(y)
        model = lgb.LGBMRegressor(**PARAMS).fit(X[ok], y[ok])
        te_days = p.dates[(p.dates >= start) & (p.dates < f'{year + 1}-01-01')]
        Xt = table(te_days, pred_mask)
        s = pd.Series(model.predict(Xt), index=Xt.index).unstack()
        score.loc[s.index, s.columns] = s.to_numpy(dtype='float32')
        print(f'{year}: 학습 {ok.sum():,}개 ({tr_days[0].date()} ~ {tr_days[-1].date()}), 예측 {len(Xt):,}개', flush=True)
    return score


def self_check():
    """미래 자료가 학습에 안 들어가는지: 2013년 학습 표본의 마지막 날 + 21거래일 < 2013년 첫 거래일"""
    dates = pd.bdate_range('2011-01-03', '2013-12-31')
    sample = dates[np.arange(260, len(dates), H)]
    start = dates[dates.searchsorted(pd.Timestamp('2013-01-01'))]
    cut = dates[dates.searchsorted(start) - H]
    last = sample[sample < cut][-1]
    assert dates[dates.searchsorted(last) + H] < start or dates[dates.searchsorted(last) + H] == start, (last, start)


def main():
    self_check()
    p = load_panel('2010-01-01', VALID[1])
    f = features(p)
    print('특징:', ', '.join(f))
    score = score_of(p, f)
    judge(p, score, name='월 단위 LightGBM')
    judge(p, momentum(p), name='(참고) 12-1 모멘텀만')


if __name__ == '__main__':
    main()
