"""봉인 구간(2025 ~) 최종 점검: 모멘텀 + 저변동성 + MAX 필터 두 버전 (60절) — 2026-12-16, 사용자 승인

    python -m research.examples.final_momentum_max

딱 한 번 돌림. 결과가 나빠도 규칙을 바꾸지 않음. 실행 전 확정 (58 · 59절 그대로):
    1  업종 중립 12-1 모멘텀 + 1년 저변동성, 시총 상위 300 안 MAX 상위 20% 빼기, 월 1회, 늘 100% 투자
    2  1 + 코스피 120일선 아래면 비중 50%, 남는 현금 연 2% 이자 (research/timing.py)
    판정 : judge(final=True)와 같은 기준 — 6개 설정 중앙값, 코스피 + 5%p 이상, 낙폭 코스피보다 작게
    가상 장부엔 둘 중 '통과한 쪽', 둘 다 통과·둘 다 탈락이면 샤프가 높은 쪽을 올림 (둘 다 탈락이면 올릴지 사용자와 다시 정함)
"""
import numpy as np

from research import factors as f
from research.data import load_panel
from research.engine import backtest, stats_of
from research.evaluate import FINAL, GRID, passes
from research.examples.lottery_max import max_ret
from research.examples.momentum_max_filter import lottery_mask
from research.timing import CASH, exposure, overlay


def main():
    p = load_panel('2023-06-01')                     # 1년 저변동성 · 12개월 모멘텀 계산용 여유
    score = f.combine(f.momentum(p, 12, 1), f.low_volatility(p, 250)).where(lottery_mask(max_ret(p), p.mcap))
    w = exposure(p.kospi)
    a, b = FINAL
    k = stats_of(p.kospi.loc[a:b])
    eqs = [backtest(p, score, a, b, size=u, n=n, neutral=True).equity for u, n in GRID]
    med = lambda rs: {x: float(np.median([r[x] for r in rs])) for x in ('cagr', 'mdd', 'sharpe')}
    print(f'시험 {p.dates[p.dates >= a][0]:%Y-%m-%d} ~ {p.dates[-1]:%Y-%m-%d} (120일선 아래 {(w.loc[a:] < 1).mean():.0%}) '
          f'| 코스피 {k["cagr"]:+.1%}, {k["mdd"]:.0%} | 기준 {k["cagr"] + 0.05:+.1%} 이상, 낙폭 {k["mdd"]:.0%}보다 작게')
    for name, rs in (('1 MAX 필터 (100% 투자)', [stats_of(e) for e in eqs]),
                     ('2 + 120일선 비중 조절 (이자 2%)', [stats_of(overlay(e, w, cash=CASH)) for e in eqs])):
        m = med(rs)
        each = ' / '.join(format(r['cagr'], '+.1%') for r in rs)
        print(f'{name}: {m["cagr"]:+.1%}, 낙폭 {m["mdd"]:.0%}, 샤프 {m["sharpe"]:.2f} | 설정별 {each} | {"통과" if passes(m, k, 0.05) else "탈락"}')


if __name__ == '__main__':
    main()
