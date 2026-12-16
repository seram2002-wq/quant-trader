"""모멘텀 전략에 '복권 종목 빼기' 필터 (58절) — 2026-12-16

    python -m research.examples.momentum_max_filter

57절 후속. 실행 전 확정:
    필터 : 그날 시총 상위 300 안에서 MAX(최근 21거래일 최대 하루 수익률) 상위 20%는 사지 않음 (점수를 비움, 보유 중이면 다음 교체 때 팖)
    기본 2개 (필터 없음 / 있음을 같은 조건으로 비교):
        A 12-1 모멘텀
        B 업종 중립 12-1 모멘텀 + 1년 저변동성 (지금까지 가장 가까웠던 조합, 61행)
    판정 : judge 그대로 (월 1회). 필터 효과 = 필터 있음 − 없음 연 수익률·낙폭 (6개 설정 중앙값)
"""
import numpy as np
import pandas as pd

from research import factors as f
from research.data import load_panel
from research.examples.lottery_max import max_ret
from research.evaluate import judge

TOP, CUT = 300, 0.80


def lottery_mask(mx, mcap, top=TOP, cut=CUT):
    """True = 살 수 있음. 시총 상위 top 안에서 MAX 순위가 cut 이하 (범위 밖 종목은 그대로 둠)"""
    big = mcap.rank(axis=1, ascending=False) <= top
    r = mx.where(big).rank(axis=1, pct=True)
    return ~(r > cut)


def self_check():
    mx = pd.DataFrame([[0.30, 0.01, 0.02, 0.03, 0.04]])
    mc = pd.DataFrame([[5., 4, 3, 2, 1]])
    m = lottery_mask(mx, mc, top=5, cut=0.8)
    assert m.values.tolist() == [[False, True, True, True, True]]


def main():
    self_check()
    p = load_panel('2010-06-01')
    ok = lottery_mask(max_ret(p), p.mcap)
    bases = {'A 12-1 모멘텀': (f.momentum(p, 12, 1), False),
             'B 업종 중립 모멘텀 + 저변동성': (f.combine(f.momentum(p, 12, 1), f.low_volatility(p, 250)), True)}
    for name, (score, neutral) in bases.items():
        judge(p, score, name=f'{name} (필터 없음)', every=21, neutral=neutral)
        judge(p, score.where(ok), name=f'{name} + MAX 상위 20% 빼기', every=21, neutral=neutral)


if __name__ == '__main__':
    main()
