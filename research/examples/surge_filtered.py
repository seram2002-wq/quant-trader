"""급등주 재현에 43절 거름망을 넣어 다시 돌리기 (44절) — 2026-12-15

    python -m research.examples.surge_filtered

거름망 (43절에서 두 구간 모두 거래당 수익이 나아진 것만, 실행 전 확정)
    ① 시총 하위 거르기: 매수일 시총이 탐색 구간(2012 ~ 2019) 재현 거래의 시총 하위 1/3 경계보다 작으면 사지 않음 (모든 트리거)
    ② 많이 오른 종목 거르기 (해당 트리거가 걸린 종목만):
        20일 수익이 탐색 거래 상위 1/3 경계보다 크고, 거래량 급증·시총 대비 자금·역발상 가치 중 하나가 걸림
        60일 수익이 탐색 거래 상위 1/3 경계보다 크고, 역발상 가치가 걸림
    경계는 탐색 구간 거래로만 정하고 두 구간에 같은 값을 씀. 거른 자리는 다음 순위 후보로 채움
비교: 거름망 없음(24절 재현), ①만, ① + ②
판정: 24절과 같은 passes. 주의: 43절이 2020 ~ 2024를 보고 고른 거름망이라 검증 구간 결과는 사후 선택이 섞임 → 통과해도 봉인 구간 확인 전엔 채택 근거 아님
"""
import numpy as np
import pandas as pd

from research.data import load_panel
from research.engine import stats_of
from research.evaluate import SEARCH, VALID, passes
from research.examples.surge_prism import TRIGGERS, build, self_check, simulate

R20_TRIG = ['거래량 급증', '시총 대비 자금', '역발상 가치']
R60_TRIG = ['역발상 가치']


def main():
    self_check()
    p = load_panel('2011-01-01', VALID[1])
    d = build(p)
    C = d['C']
    r20 = C / np.roll(C, 20, axis=0) - 1; r20[:20] = np.nan
    r60 = C / np.roll(C, 60, axis=0) - 1; r60[:60] = np.nan
    mc = p.mcap.to_numpy()
    sd = np.where((p.dates >= SEARCH[0]) & (p.dates <= SEARCH[1]))[0]
    _, tr = simulate(sd, d, 'D', 'P')
    e, c = np.array([x[4] for x in tr]), np.array([x[5] for x in tr])
    cut_mc = np.nanquantile(mc[e, c], 1 / 3)
    cut20, cut60 = np.nanquantile(r20[e, c], 2 / 3), np.nanquantile(r60[e, c], 2 / 3)
    print(f'경계 (탐색 거래 {len(tr)}건): 시총 {cut_mc / 1e8:,.0f}억, 20일 수익 {cut20:+.0%}, 60일 수익 {cut60:+.0%}')
    hits = d['hits']
    h20 = np.any(hits[[TRIGGERS.index(k) for k in R20_TRIG]], axis=0)
    h60 = np.any(hits[[TRIGGERS.index(k) for k in R60_TRIG]], axis=0)
    small = ~(mc >= cut_mc)                                         # 시총 없음도 거름
    hot = (h20 & (r20 > cut20)) | (h60 & (r60 > cut60))
    variants = {'거름망 없음': None, '① 시총 하위 거름': ~small, '① + ② 많이 오른 종목도': ~small & ~hot}
    for name, allow in variants.items():
        for label, (a, b), extra in (('탐색', SEARCH, 0.0), ('검증', VALID, 0.05)):
            days = np.where((p.dates >= a) & (p.dates <= b))[0]
            k = stats_of(p.kospi.iloc[days])
            curve, trades = simulate(days, d, 'D', 'P', allow=allow)
            s = stats_of(pd.Series(curve, index=p.dates[days]))
            r = np.array([x[0] for x in trades])
            print(f"{name:<14} {label} {a[:4]}~{b[:4]}: 연 {s['cagr']:+.1%}, 낙폭 {s['mdd']:.0%}, 샤프 {s['sharpe']:.2f} "
                  f"| 코스피 {k['cagr']:+.1%}, {k['mdd']:.0%} | 통과 {'예' if passes(s, k, extra) else '아니요'} "
                  f"| 거래 {len(r)}건, 거래당 {r.mean():+.2%}, 승률 {(r > 0).mean():.0%}, 대박 {(r >= 0.1).mean():.0%}", flush=True)


if __name__ == '__main__':
    main()
