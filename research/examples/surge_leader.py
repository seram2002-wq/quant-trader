"""급등주 v1 실전에서 본 '주도 업종' 가설의 일봉 시험 — 2026-12-15

    python -m research.examples.surge_leader

왜: 실전 급등주 v1 28건(11-30 ~ 12-14)에서 주도 업종 트리거가 붙은 7건 평균 +9.4% (승률 86%),
    나머지 21건 -3.4%. 하락장 3주·28건이라 가설일 뿐이라 일봉 2012 ~ 2024로 시험.
자료·규칙: 24절 재현(research/examples/surge_prism.py)과 같음. 후보를 주도 업종 트리거 하나로만 좁힘
    주도 업종 = 지난 20일 업종 평균 수익률 상위 2업종(시총 5000억 이상 종목끼리) × 거래대금 상위 100,
    그 안에서 30일 수익률 30 + 거래대금 20 + 시가총액 20 점수 상위 10종목
    매수·매도·비용·자금은 24절과 같음 (그날 종가 매수, 하루 최대 3종목, 최대 10종목 × 10%, -7% 손절·트레일링·50일선·추세 약화)
후보 2개 (실행 전 확정, 결과를 보고 바꾸지 않음)
    L-A : 주도 업종 점수 순
    L-B : 60거래일 상대강도 순 (실전에서 이긴 쪽이 이미 강한 추세였음)
판정 (실행 전 확정, 24절과 같음): research.evaluate.passes
    탐색 2012~2019 연 수익 ≥ 코스피, 검증 2020~2024 연 수익 ≥ 코스피 + 5%p, 두 구간 모두 낙폭이 코스피보다 작음
    둘 다 맞는 후보가 있으면 '근거 있음'
    참고: 24절 측정(트리거 혼합 안의 주도 업종 거래)은 탐색 53건 -0.85%, 검증 45건 +2.31%
"""
import numpy as np
import pandas as pd

from research.data import load_panel
from research.engine import stats_of
from research.evaluate import SEARCH, VALID, passes
from research.examples.surge_prism import build, self_check, simulate

LEADER = 6


def main():
    self_check()
    p = load_panel('2011-01-01', VALID[1])                       # 2025년 이후는 불러오지 않음
    d = build(p, only=LEADER)
    assert set(np.unique(d['first'][d['first'] >= 0])) <= {LEADER}
    for rk, rname in (('A', '주도 업종 점수 순'), ('B', '상대강도 순')):
        verdict = []
        print(f'L-{rk} {rname}')
        for label, (a, b), extra in (('탐색', SEARCH, 0.0), ('검증', VALID, 0.05)):
            days = np.where((p.dates >= a) & (p.dates <= b))[0]
            k = stats_of(p.kospi.iloc[days])
            curve, trades = simulate(days, d, rk, 'P')
            s = stats_of(pd.Series(curve, index=p.dates[days]))
            ok = passes(s, k, extra)
            verdict.append(ok)
            r = np.array([x[0] for x in trades]) if trades else np.zeros(0)
            why = pd.Series([x[2] for x in trades]).value_counts().to_dict()
            print(f'  {label} {a[:4]}~{b[:4]}: 연 {s["cagr"]:+.1%}, 낙폭 {s["mdd"]:.0%}, 샤프 {s["sharpe"]:.2f}'
                  f' | 코스피 연 {k["cagr"]:+.1%}, 낙폭 {k["mdd"]:.0%} | 통과 {"예" if ok else "아니요"}'
                  f'\n      거래 {len(r)}건, 승률 {np.mean(r > 0):.0%}, 거래당 {r.mean():+.2%}, '
                  f'평균 보유 {np.mean([x[1] for x in trades]):.1f}일, 청산 {why}', flush=True)
        print(f'  판정: {"근거 있음" if all(verdict) else "근거 없음"}')


if __name__ == '__main__':
    main()
