"""가치 모델 + 차트 모델을 따로 학습해 50:50으로 합치기 (35절 변형 A) — 2026-12-15

    python -m research.examples.monthly_lgbm_split

왜: 35절은 특징 19개를 한 모델에 넣어 학습 기간에 잘 통한 가치 쪽으로 쏠림 (코로나 직전 금융주 11개, PBR 0.52).
    섞는 비중을 모델에 맡기지 않고 고정한다.
바꾼 것 하나 (실행 전 확정)
    가치 모델 : PBR, 이익수익률(1/PER), 배당수익률
    차트 모델 : 35절의 나머지 16개 (수익률 5·21·63·126일, 12-1 모멘텀, 변동성 2개와 비, 최대 일간 수익, 회전율, 시총,
                거래대금, 252일 고점 대비, 20·60일선 대비, 비유동성)
    합치기    : 날마다 각 모델 예측의 종목 간 순위(0 ~ 1)를 0.5씩 더함. 한쪽 예측이 없는 종목은 뺌
    학습·목표·매매·판정은 35절 그대로 (evaluate.judge)
판정 (실행 전 확정): README 채택 기준. 2020 ~ 2024는 35 ~ 37절에서 봤으므로 이번 한 번만 보고 규칙을 바꾸지 않음.
    통과하면 2025 이후 봉인 구간 최종 확인은 사용자 승인 뒤 한 번
참고: 가치 모델만, 차트 모델만 같은 판정, 그리고 해마다 세 점수의 수익 (상위 200 × 20종목)
"""
import numpy as np
import pandas as pd

from research.data import load_panel
from research.engine import backtest
from research.evaluate import VALID, judge
from research.examples.monthly_lgbm import features, score_of

VALUE = ('pbr', 'ey', 'div')


def combine(a, b):
    both = a.notna() & b.notna()                  # 두 예측이 다 있는 종목끼리 순위
    ra, rb = a.where(both).rank(axis=1, pct=True), b.where(both).rank(axis=1, pct=True)
    return 0.5 * ra + 0.5 * rb


def self_check():
    a = pd.DataFrame([[1.0, 2.0, 3.0]])
    b = pd.DataFrame([[2.0, 1.0, np.nan]])
    c = combine(a, b)
    assert c.iloc[0, 0] == c.iloc[0, 1] == 0.75 and np.isnan(c.iloc[0, 2]), c


def main():
    self_check()
    p = load_panel('2010-01-01', VALID[1])
    f = features(p)
    assert all(k in f for k in VALUE), '거래소 PER·PBR 자료가 없습니다'
    print('== 가치 모델 학습')
    sv = score_of(p, {k: f[k] for k in VALUE})
    print('== 차트 모델 학습')
    sc = score_of(p, {k: v for k, v in f.items() if k not in VALUE})
    both = combine(sv, sc)
    judge(p, both, name='가치 모델 + 차트 모델 50:50')
    judge(p, sv, name='(참고) 가치 모델만')
    judge(p, sc, name='(참고) 차트 모델만')
    print('\n해마다 (상위 200 × 20종목): 합침 / 가치만 / 차트만 / 코스피')
    for y in range(2012, 2025):
        a, b = f'{y}-01-01', f'{y}-12-31'
        g = lambda s: backtest(p, s, a, b, size=200, n=20).equity
        eqs = [g(s) for s in (both, sv, sc)]
        k = p.kospi.loc[a:b]
        print(f'  {y}: ' + ' / '.join(f'{e.iloc[-1] / e.iloc[0] - 1:+.0%}' for e in eqs) + f' / {k.iloc[-1] / k.iloc[0] - 1:+.0%}')


if __name__ == '__main__':
    main()
