"""58절 가장 가까운 조합(B + MAX 필터)에 37절 비중 조절을 더함 (59절) — 2026-12-16

    python -m research.examples.momentum_max_timing

실행 전 확정:
    전략 : 업종 중립 12-1 모멘텀 + 1년 저변동성, 시총 상위 300 안 MAX 상위 20% 빼기 (58절 B + 필터 그대로)
    비중 : 코스피가 120일 평균 아래면 다음 날부터 50% (나머지 현금, 이자 0), 바꿀 때 비용 (37절 exposure · overlay 그대로)
    판정 : 37절과 같음 — 6개 설정 각각에 비중 조절을 씌운 뒤 중앙값, passes() 기준 (탐색 코스피 이상, 검증 + 5%p, 낙폭 코스피보다 작게)
"""
import numpy as np

from research import factors as f
from research.data import load_panel
from research.engine import backtest, stats_of
from research.evaluate import GRID, SEARCH, VALID, passes
from research.examples.lottery_max import max_ret
from research.examples.momentum_max_filter import lottery_mask
from research.timing import CASH, exposure, overlay


def main():
    p = load_panel('2010-06-01')
    score = f.combine(f.momentum(p, 12, 1), f.low_volatility(p, 250)).where(lottery_mask(max_ret(p), p.mcap))
    w = exposure(p.kospi)
    med = lambda rs: {x: float(np.median([r[x] for r in rs])) for x in ('cagr', 'mdd', 'sharpe')}
    verdict = []
    for label, (a, b), extra in (('탐색', SEARCH, 0.0), ('검증', VALID, 0.05)):
        k = stats_of(p.kospi.loc[a:b])
        base, timed = [], []
        for u, n in GRID:
            eq = backtest(p, score, a, b, size=u, n=n, neutral=True).equity
            base.append(stats_of(eq))
            timed.append(stats_of(overlay(eq, w, cash=CASH)))
        mb, mt = med(base), med(timed)
        ok = passes(mt, k, extra)
        verdict.append(ok)
        each = ' / '.join(format(r['cagr'], '+.1%') for r in timed)
        print(f'{label} {a[:4]} ~ {b[:4]} (120일선 아래 {(w.loc[a:b] < 1).mean():.0%}): 코스피 {k["cagr"]:+.1%}, {k["mdd"]:.0%} | '
              f'필터만 {mb["cagr"]:+.1%}, {mb["mdd"]:.0%}, 샤프 {mb["sharpe"]:.2f} | + 비중 조절 {mt["cagr"]:+.1%}, {mt["mdd"]:.0%}, 샤프 {mt["sharpe"]:.2f} '
              f'| 설정별 {each} | {"통과" if ok else "아니요"}')
    print('판정:', '통과' if all(verdict) else '탈락')


if __name__ == '__main__':
    main()
