"""매수 다음 날 외국인 대량 순매도를 매도 신호로: 그날 주가 하락을 통제하고도 남나 (49절) — 2026-12-15

    python -m research.examples.surge_foreign_exit [투자자 (기본 외국인, 예: 기관합계)]

48절의 후속. 48절에서 데이터를 이미 봤으므로 사후 검정이다. 실행 전 확정:
    대상  : 24절 재현 거래 중 하루 넘게 보유한 것 (탐색 2016 ~ 2019, 검증 2020 ~ 2024)
    신호  : 매수 다음 날 외국인 순매수 거래대금 ÷ 거래대금 ≤ −10%
    결과  : 그날 종가부터 원래 매도까지 남은 수익
    통제  : 그날 종목 등락으로 10구간(기간마다 십분위)을 나누고, 구간 안에서 신호 vs 나머지 차이 (구간 고정효과).
            추가로 그날 코스피 등락도 함께 넣은 회귀. 매수일로 묶은 t
    인정  : 차이가 두 구간 모두 음수, 탐색 t ≤ −2.5, 검증 t ≤ −2
    규칙 효과 (참고): 신호가 나면 그날 종가에 판다고 할 때 거래당 평균 수익 변화 (자리 비움·재매수 효과는 무시)
"""
import sys

import numpy as np
import pandas as pd

from research.data import load_panel
from research.evaluate import VALID
from research.examples.surge_foreign import BIG_SELL, PERIODS, flow_matrix, ratio
from research.examples.surge_prism import FEE, SLIP, TAX, build, simulate


def fe_diff(y, x, groups, cluster, extra=None):
    """구간 고정효과(+추가 변수)를 뺀 뒤 x의 계수와 매수일로 묶은 t"""
    df = pd.DataFrame({'y': y, 'x': x, 'g': groups, 'c': cluster})
    cols = ['y', 'x'] + ([f'e{i}' for i in range(extra.shape[1])] if extra is not None else [])
    if extra is not None:
        for i in range(extra.shape[1]):
            df[f'e{i}'] = extra[:, i]
    df = df.dropna()
    dm = df[cols] - df.groupby('g')[cols].transform('mean')
    X = dm[cols[1:]].to_numpy(); Y = dm['y'].to_numpy()
    beta = np.linalg.lstsq(X, Y, rcond=None)[0]
    e = Y - X @ beta
    XtX_inv = np.linalg.inv(X.T @ X)
    S = pd.DataFrame(X * e[:, None]).groupby(df['c'].to_numpy()).sum().to_numpy()
    se = np.sqrt(np.diag(XtX_inv @ (S.T @ S) @ XtX_inv))
    return beta[0], beta[0] / se[0]


def self_check():
    rng = np.random.default_rng(0)
    g = np.repeat(np.arange(10), 200)
    x = (rng.random(2000) < 0.3).astype(float)
    y = g * 0.1 - 0.02 * x + rng.normal(0, 0.01, 2000)
    b, t = fe_diff(y, x, g, np.arange(2000))
    assert abs(b + 0.02) < 0.003 and t < -10


def main():
    self_check()
    p = load_panel('2015-06-01', VALID[1])
    d = build(p)
    C, V = d['C'], d['V']
    who = sys.argv[1] if len(sys.argv) > 1 else '외국인'
    F = flow_matrix(p.dates, p.codes, who)
    print(f'투자자: {who}')
    kret = p.kospi.pct_change().to_numpy()
    for label, (a, b) in PERIODS.items():
        days = np.where((p.dates >= pd.Timestamp(a)) & (p.dates <= pd.Timestamp(b)))[0]
        _, trades = simulate(days, d, 'D', 'P')
        rows = []
        for r, held, why, _, e, c in trades:
            if held <= 1:
                continue
            f = ratio(F, V, e + 1, e + 1, c)
            if np.isnan(f):
                continue
            early = C[e + 1, c] * (1 - SLIP) * (1 - FEE - TAX) / (C[e, c] * (1 + SLIP) * (1 + FEE)) - 1
            rows.append({'r': r, 'early': early, 'rest': (1 + r) * C[e, c] / C[e + 1, c] - 1, 'sig': float(f <= BIG_SELL),
                         'chg': C[e + 1, c] / C[e, c] - 1, 'mkt': kret[e + 1], 'day': e})
        t = pd.DataFrame(rows)
        t['bin'] = pd.qcut(t['chg'], 10, labels=False, duplicates='drop')
        b1, t1 = fe_diff(t.rest.to_numpy(), t.sig.to_numpy(), t.bin.to_numpy(), t.day.to_numpy())
        b2, t2 = fe_diff(t.rest.to_numpy(), t.sig.to_numpy(), t.bin.to_numpy(), t.day.to_numpy(),
                         extra=t[['chg', 'mkt']].to_numpy())
        new = np.where(t.sig == 1, t.early, t.r)
        print(f'\n== {label}: 대상 {len(t)}건, 신호 {int(t.sig.sum())}건 ({t.sig.mean():.0%})')
        print(f'   통제 없음        신호 남은 수익 {t[t.sig == 1].rest.mean():+.2%} / 나머지 {t[t.sig == 0].rest.mean():+.2%}')
        print(f'   등락 10구간 안   차이 {b1:+.2%} (t {t1:+.1f})')
        print(f'   + 등락·코스피    차이 {b2:+.2%} (t {t2:+.1f})')
        print(f'   신호 그날 등락 평균 {t[t.sig == 1].chg.mean():+.2%} / 나머지 {t[t.sig == 0].chg.mean():+.2%}')
        print(f'   규칙 효과(참고) 거래당 평균 {t.r.mean():+.2%} → {new.mean():+.2%}, 신호 거래만 {t[t.sig == 1].r.mean():+.2%} → {t[t.sig == 1].early.mean():+.2%}')


if __name__ == '__main__':
    main()
