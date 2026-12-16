"""복권 종목 피하기 (MAX, Bali·Cakici·Whitelaw 2011) — 월 단위 (57절) — 2026-12-16

    python -m research.examples.lottery_max

실행 전 확정 (3개만, 결과 보고 늘리지 않음):
    MAX = 최근 21거래일 중 가장 큰 하루 수익률. 점수 = −MAX (하루 급등이 작았던 종목을 삼)
    A  −MAX
    B  −MAX, 업종 중립
    C  −MAX + 12-1 모멘텀 (같은 비중, 지금까지 가장 가까웠던 모멘텀 조합과 비교용)
    판정 : research.evaluate.judge 그대로 (월 1회 교체)
    보조 : 시총 상위 300에서 달마다 MAX와 다음 21거래일 수익의 순위 상관(IC) 평균과 t. 문헌대로면 음수
"""
import numpy as np
import pandas as pd

from research import factors as f
from research.data import load_panel
from research.evaluate import SEARCH, VALID, judge


def max_ret(p, days=21):
    return p.ret.rolling(days, min_periods=15).max()


def monthly_ic(p, x, a, b, size=300, h=21):
    fwd = p.idx.shift(-h) / p.idx - 1
    days = p.dates[(p.dates >= a) & (p.dates <= b)][::h]
    ics = []
    for d in days:
        top = p.mcap.loc[d].nlargest(size).index
        u, v = x.loc[d, top], fwd.loc[d, top]
        ok = u.notna() & v.notna()
        if ok.sum() > 50:
            ics.append(u[ok].rank().corr(v[ok].rank()))
    ics = np.array(ics)
    return ics.mean(), ics.mean() / ics.std(ddof=1) * np.sqrt(len(ics))


def self_check():
    r = pd.DataFrame({'a': [0.01] * 20 + [0.15], 'b': [0.02] * 21})
    class P: ret = r
    m = max_ret(P)
    assert m['a'].iloc[-1] == 0.15 and m['b'].iloc[-1] == 0.02


def main():
    self_check()
    p = load_panel('2010-06-01')
    mx = max_ret(p)
    for label, (a, b) in (('탐색', SEARCH), ('검증', VALID)):
        ic, t = monthly_ic(p, mx, a, b)
        print(f'{label}: MAX와 다음 달 수익 IC {ic:+.3f} (t {t:+.1f})')
    judge(p, -mx, name='A 복권 종목 피하기 (−MAX)', every=21)
    judge(p, -mx, name='B 복권 종목 피하기 (−MAX, 업종 중립)', every=21, neutral=True)
    judge(p, f.combine(-mx, f.momentum(p, 12, 1)), name='C −MAX + 12-1 모멘텀', every=21)


if __name__ == '__main__':
    main()
