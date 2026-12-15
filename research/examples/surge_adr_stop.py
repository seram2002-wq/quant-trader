"""급등주 손절 폭을 종목 변동성에 맞추기 (41절) — 2026-12-15

    python -m research.examples.surge_adr_stop

왜: 40절에서 많이 오른·비싼·작은(= 변동성 큰) 종목이 −7% 고정 손절에 2배 가까이 자주 걸리지만 거래당 수익은 같음.
바꾼 것 하나 (실행 전 확정): 손절 폭 = 매수일 ADR(20일 평균 (고가 − 저가) ÷ 종가) × 2, 4% ~ 20%로 자름
    나머지(트리거·순위 '프리즘 혼합'·국면 '프리즘대로'·트레일링·50일선·추세 약화·비용)는 24절 재현 그대로
판정 (실행 전 확정): 24절과 같은 passes (탐색 2012~2019 ≥ 코스피, 검증 2020~2024 ≥ 코스피 + 5%p, 두 구간 낙폭 < 코스피)
    그리고 −7% 고정 대비 연 수익·샤프가 두 구간 모두 나아야 '개선'
"""
import numpy as np
import pandas as pd

from research.data import load_panel
from research.engine import stats_of
from research.evaluate import SEARCH, VALID, passes
from research.examples.surge_prism import build, self_check, simulate

K = 2.0


def main():
    self_check()
    p = load_panel('2011-01-01', VALID[1])
    d = build(p)
    res = {}
    for name, arg in (('−7% 고정', None), (f'ADR × {K:g}', K)):
        for label, (a, b), extra in (('탐색', SEARCH, 0.0), ('검증', VALID, 0.05)):
            days = np.where((p.dates >= a) & (p.dates <= b))[0]
            k = stats_of(p.kospi.iloc[days])
            curve, trades = simulate(days, d, 'D', 'P', stop_adr=arg)
            s = stats_of(pd.Series(curve, index=p.dates[days]))
            t = pd.DataFrame(trades, columns=['ret', 'held', 'why', 'trig', 'entry', 'code'])
            stops = t[t['why'] == '손절']
            width = [float(np.clip(np.nan_to_num(K * d['adr'][e, c], nan=0.07), 0.04, 0.20)) for e, c in zip(t['entry'], t['code'])]
            res[(name, label)] = s
            print(f"{name:<9} {label} {a[:4]}~{b[:4]}: 연 {s['cagr']:+.1%}, 낙폭 {s['mdd']:.0%}, 샤프 {s['sharpe']:.2f} "
                  f"| 코스피 {k['cagr']:+.1%}, {k['mdd']:.0%} | 통과 {'예' if passes(s, k, extra) else '아니요'}\n"
                  f"          거래 {len(t)}건, 거래당 {t['ret'].mean():+.2%}, 승률 {(t['ret'] > 0).mean():.0%}, 평균 보유 {t['held'].mean():.1f}일, "
                  f"손절 {len(stops)}건({len(stops) / len(t):.0%}) 평균 {stops['ret'].mean():+.1%}"
                  + (f", ADR 손절 폭 중앙 {np.median(width):.1%}" if arg else ''), flush=True)
    better = all(res[(f'ADR × {K:g}', l)][x] > res[('−7% 고정', l)][x] for l in ('탐색', '검증') for x in ('cagr', 'sharpe'))
    print('\n−7% 고정 대비 개선 (두 구간 연 수익·샤프 모두):', '예' if better else '아니요')


if __name__ == '__main__':
    main()
