"""35절 월 단위 LightGBM: ① 시장 급락 때 비중 줄이기 ② 언제 뒤처지는지 판단할 기준 찾기 — 2026-12-15

    python -m research.examples.monthly_lgbm_timing [점수 pickle (없으면 다시 계산)]

① 비중 줄이기 (실행 전 확정, 바꾼 것 하나)
    전날 코스피 종가가 120일 평균 아래면 투자 비중 50%, 위면 100% (나머지는 현금, 이자 없음)
    35절 종목 고르기 결과(6개 설정 각각)의 날마다 수익에 비중을 곱함. 비중이 바뀔 때 바뀐 몫 × 0.33%(왕복 비용 전부)를 뺌 (보수적)
    shortcut: 종목 수를 실제로 줄여 사고파는 대신 자산 곡선에 비중을 곱함. 통과하면 backtest 안에서 다시 계산
    판정: README 채택 기준(6개 설정 중앙값). 2020 ~ 2024 종목 점수는 35절에서 봤으므로 탐색 2012 ~ 2019 통과가 조건, 검증은 참고
② 뒤처지는 때 (실행 전 확정)
    대상: 상위 200 × 20종목 설정의 다음 21거래일 수익 − 상위 200 동일 비중의 같은 기간 수익 (겹치지 않게 21일마다)
    후보 지표 6개 (그날까지 자료만): 코스피 120일선 대비, 코스피 60일 수익, 코스피 20일 변동성,
        성장 − 가치 모멘텀 (상위 200 안 PBR 상위 1/3 − 하위 1/3의 63일 수익 차), 대형 − 나머지 모멘텀 (시총 상위 50 − 나머지 150의 63일 수익 차),
        종목 간 흩어짐 (상위 200의 21일 수익 표준편차)
    '기준'으로 인정: 2012 ~ 2019와 2020 ~ 2024에서 순위 상관 부호가 같고 둘 다 |t| ≥ 2
"""
import sys

import numpy as np
import pandas as pd

from research.data import load_panel
from research.engine import backtest, equal_weight, stats_of
from research.evaluate import GRID, SEARCH, VALID, passes
from research.examples.monthly_lgbm import features, score_of

COST = 0.0033


def exposure(kospi):
    return pd.Series(np.where(kospi < kospi.rolling(120).mean(), 0.5, 1.0), index=kospi.index).shift(1).fillna(1.0)


def overlay(eq, w):
    r = eq.pct_change().fillna(0)
    w = w.reindex(eq.index)
    out = (1 + w * r - w.diff().abs().fillna(0) * COST).cumprod()
    return out * eq.iloc[0]


def self_check():
    eq = pd.Series([100, 110, 99, 99.0])
    w = pd.Series([1, 1, 0.5, 0.5])
    o = overlay(eq, w)
    assert abs(o.iloc[1] - 110) < 1e-9 and abs(o.iloc[2] / o.iloc[1] - (1 - 0.05 - 0.5 * COST)) < 1e-9, o.tolist()


def part1(p, score):
    w = exposure(p.kospi)
    print('== ① 코스피 120일선 아래면 비중 50%')
    print(f'   120일선 아래 날 비율: 탐색 {(w.loc[SEARCH[0]:SEARCH[1]] < 1).mean():.0%}, 검증 {(w.loc[VALID[0]:VALID[1]] < 1).mean():.0%}')
    ok = []
    for label, (a, b), extra in (('탐색', SEARCH, 0.0), ('검증', VALID, 0.05)):
        k = stats_of(p.kospi.loc[a:b])
        base, timed = [], []
        for u, n in GRID:
            eq = backtest(p, score, a, b, size=u, n=n).equity
            base.append(stats_of(eq))
            timed.append(stats_of(overlay(eq, w)))
        med = lambda rs: {x: float(np.median([r[x] for r in rs])) for x in ('cagr', 'mdd', 'sharpe')}
        mb, mt = med(base), med(timed)
        ok.append(passes(mt, k, extra))
        print(f'   {label} {a[:4]}~{b[:4]}: 비중 조절 {mt["cagr"]:+.1%}, 낙폭 {mt["mdd"]:.0%}, 샤프 {mt["sharpe"]:.2f}'
              f' | 그대로 {mb["cagr"]:+.1%}, 낙폭 {mb["mdd"]:.0%} | 코스피 {k["cagr"]:+.1%}, 낙폭 {k["mdd"]:.0%}'
              f' | 설정별 {" / ".join(format(r["cagr"], "+.1%") for r in timed)} | 통과 {"예" if ok[-1] else "아니요"}')
    print(f'   판정: 탐색 {"통과" if ok[0] else "탈락"} (검증 {"통과" if ok[1] else "탈락"}, 참고)')


def part2(p, score, f):
    I = p.idx
    top200 = p.mcap.where(p.eligible).rank(axis=1, ascending=False) <= 200
    top50 = p.mcap.where(p.eligible).rank(axis=1, ascending=False) <= 50
    r63, r21 = I / I.shift(63) - 1, I / I.shift(21) - 1
    pbr_rank = f['pbr'].where(top200).rank(axis=1, pct=True)
    grow, val = pbr_rank >= 2 / 3, pbr_rank <= 1 / 3
    # 63일 수익은 63일 전 구성으로 봐야 하지만, 여기선 지금 구성의 지난 수익 (shortcut: 생존 종목 기준, 지표용이라 허용)
    ind = pd.DataFrame({
        'ma120': p.kospi / p.kospi.rolling(120).mean() - 1,
        'k60': p.kospi / p.kospi.shift(60) - 1,
        'kvol': p.kospi.pct_change().rolling(20).std(),
        'grow_val': r63.where(grow).mean(axis=1) - r63.where(val).mean(axis=1),
        'big_rest': r63.where(top50).mean(axis=1) - r63.where(top200 & ~top50).mean(axis=1),
        'disp': r21.where(top200).std(axis=1),
    })
    print('\n== ② 다음 21일 (전략 − 동일 비중)을 미리 알려 주는 지표 (순위 상관, t)')
    res = {}
    for label, (a, b) in (('탐색', SEARCH), ('검증', VALID)):
        eq = backtest(p, score, a, b, size=200, n=20).equity
        ew = equal_weight(p, a, b).equity
        days = eq.index[::21]
        nxt = lambda s: s.reindex(days).shift(-1) / s.reindex(days) - 1
        y = (nxt(eq) - nxt(ew)).dropna()
        x = ind.shift(1).reindex(y.index)                   # 전날까지 자료
        n = len(y)
        res[label] = {}
        for c in ind:
            rho = x[c].corr(y, 'spearman')
            res[label][c] = (rho, rho * np.sqrt((n - 2) / max(1 - rho ** 2, 1e-9)))
        print(f'   {label}: 달 {n}개, 전략이 동일 비중을 이긴 달 {(y > 0).mean():.0%}, 평균 차 {y.mean():+.2%}')
    for c in ind:
        (r1, t1), (r2, t2) = res['탐색'][c], res['검증'][c]
        ok = np.sign(r1) == np.sign(r2) and abs(t1) >= 2 and abs(t2) >= 2
        print(f'   {c:<9} 탐색 {r1:+.2f} (t {t1:+.1f}) / 검증 {r2:+.2f} (t {t2:+.1f})  {"← 기준으로 인정" if ok else ""}')


def main():
    self_check()
    p = load_panel('2010-01-01', VALID[1])
    if len(sys.argv) > 1:
        score = pd.read_pickle(sys.argv[1])
        f = features(p)
    else:
        f = features(p)
        score = score_of(p, f)
    part1(p, score)
    part2(p, score, f)


if __name__ == '__main__':
    main()
