"""1차 가치 거름망 + 2차 차트·수급 LightGBM (39절) — 2026-12-15

    python -m research.examples.monthly_lgbm_filter

왜: 38절에서 가치 특징은 다음 달 순위를 못 맞혔지만(탐색 −3.5%), 차트 모델만은 수익 기준을 넘고 낙폭(−40% vs 코스피 −36%)만 초과.
    가치는 순위 대신 '크게 무너질 비싼·적자 종목을 빼는 거름망'으로, 외국인·기관 수급은 특징으로 넣는다.
규칙 (실행 전 확정, 한 번만 실행)
    1차 거름망 (고를 때만): 그날 시총 상위 300 보통주 중
        - PBR 상위 20% 제외
        - PER이 없거나 0 이하(적자) 제외
        거래소 PER·PBR 자료가 없는 날(2013년 이전)은 거르지 않음
    2차 모델: 38절 차트 특징 16개 + 외국인·기관 월간 순매수 ÷ 시총 2개, LightGBM (학습은 거르지 않은 시총 상위 300 전체)
    매도: 월 1회 교체만 (따로 익절·손절 없음). 학습·목표·매매·판정은 35절 그대로 (evaluate.judge)
판정: README 채택 기준. 2020 ~ 2024는 이전에 봤으므로 이 결과로 규칙을 바꾸지 않음.
    이 후보와 38절 차트 모델 중 하나만 2025 이후 봉인 구간에서 한 번 최종 확인 (사용자 승인 뒤)
참고: 거름망 없이 같은 모델, 그리고 해마다 수익
"""
import numpy as np
import pandas as pd

from research.data import load_panel
from research.engine import backtest
from research.evaluate import VALID, judge
from research.examples.monthly_lgbm import features, score_of

VALUE = ('pbr', 'ey', 'div')


def value_filter(pbr, per, univ):
    """True = 살 수 있음. 그날 PBR 자료가 하나도 없으면 거르지 않음"""
    has = pbr.where(univ).notna().any(axis=1)
    rich = pbr.where(univ).rank(axis=1, pct=True) > 0.8
    loss = ~(per > 0)
    bad = (rich | loss) & univ
    return ~bad.where(has, False).astype(bool)


def self_check():
    pbr = pd.DataFrame([[0.5, 1.0, 2.0, 3.0, 9.0, 1.5], [np.nan] * 6])
    per = pd.DataFrame([[5, -1, 10, 10, 10, np.nan], [np.nan] * 6])
    univ = pd.DataFrame(True, index=pbr.index, columns=pbr.columns)
    ok = value_filter(pbr, per, univ)
    # 6개 중 PBR 순위 5/6, 6/6이 상위 20% 초과 → 3.0, 9.0 제외. −1은 적자, NaN PER도 제외
    assert ok.iloc[0].tolist() == [True, False, True, False, False, False], ok.iloc[0].tolist()
    assert ok.iloc[1].all()


def main():
    self_check()
    p = load_panel('2010-01-01', VALID[1])
    f = features(p)
    feats = {k: v for k, v in f.items() if k not in VALUE}
    for key in ('foreign', 'institution'):
        feats[key] = (p.krx[key] / p.mcap).astype('float32')
    print('특징:', ', '.join(feats))
    score = score_of(p, feats)
    univ = p.mcap.where(p.eligible).rank(axis=1, ascending=False) <= 300
    ok = value_filter(p.krx['pbr'], p.krx['per'], univ)
    filtered = score.where(ok)
    print(f"거름망이 뺀 비율 (2014 ~ 2024 평균, 상위 300 중): {1 - ok.where(univ).loc['2014':].stack().mean():.0%}")
    judge(p, filtered, name='1차 가치 거름망 + 2차 차트·수급 LightGBM')
    judge(p, score, name='(참고) 거름망 없이 차트·수급 LightGBM')
    print('\n해마다 (상위 200 × 20종목): 거름망 / 거름망 없음 / 코스피')
    for y in range(2012, 2025):
        a, b = f'{y}-01-01', f'{y}-12-31'
        eqs = [backtest(p, s, a, b, size=200, n=20).equity for s in (filtered, score)]
        k = p.kospi.loc[a:b]
        print(f'  {y}: ' + ' / '.join(f'{e.iloc[-1] / e.iloc[0] - 1:+.0%}' for e in eqs) + f' / {k.iloc[-1] / k.iloc[0] - 1:+.0%}')


if __name__ == '__main__':
    main()
