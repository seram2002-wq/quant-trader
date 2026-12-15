"""급등주 거래의 이기고 지는 이유를 상관·다변량 회귀로 — 2026-12-15

    python -m research.examples.surge_factors [실전 특징 csv]

자료: 24절 재현의 '프리즘 혼합 × 프리즘대로'(실전 v1과 같은 순위) 거래, 봉인 전 구간만. 실전 v1 28건은 마지막 확인에만 씀
특징 (매수일 종가 기준, 그날까지 자료만)
    종목: 당일 등락, 갭, 거래량 전일비(로그), 시가총액(로그), 20·60일 수익률, 20일선 이격 ÷ ADR, 처음 걸린 트리거
    시장: 국면(보통 하락 기준 더미), KOSPI 20일 변동성, 업종 쏠림(32절 정의)
순서 (실행 전 확정)
    1 단변량 : 특징별 거래 수익과 순위 상관, 탐색 2012~2019 · 검증 2020~2024 따로
    2 다변량 : 거래 수익을 표준화한 특징 전부에 회귀 (최소제곱), 오차는 매수일로 묶어 계산 (같은 날 거래끼리 안 독립)
    3 검증   : 탐색으로 맞춘 모형의 점수가 검증 구간 수익과 순위 상관 > 0, 점수 상위 1/3 거래당 > 하위 1/3 인지
    4 실전   : 실전에서도 구할 수 있는 특징만으로 탐색 모형을 다시 맞춰 실전 28건 순위 상관
'이유'로 인정 (실행 전 확정): 다변량에서 탐색 |t| ≥ 2.5, 검증 구간에서 따로 맞춰도 같은 부호 |t| ≥ 2
"""
import sys

import numpy as np
import pandas as pd

from research.data import load_panel
from research.evaluate import SEARCH, VALID
from research.examples.surge_leader_dispersion import dispersion
from research.examples.surge_prism import REGIMES, TRIGGERS, build, self_check, simulate

KR = ['강한 상승', '보통 상승', '횡보', '보통 하락', '강한 하락']
STOCK = ['chg', 'gap', 'lvr', 'lmcap', 'r20', 'r60', 'ext']
MARKET = ['kvol', 'disp']
REG = [f'국면_{k}' for i, k in enumerate(KR) if i != 3]


def ols(X, y, groups):
    """최소제곱 계수와 매수일로 묶은 t값"""
    X = np.column_stack([np.ones(len(X)), X])
    XtX_inv = np.linalg.pinv(X.T @ X)
    b = XtX_inv @ X.T @ y
    e = y - X @ b
    meat = np.zeros((X.shape[1], X.shape[1]))
    for g in np.unique(groups):
        s = X[groups == g].T @ e[groups == g]
        meat += np.outer(s, s)
    G = len(np.unique(groups))
    V = XtX_inv @ meat @ XtX_inv * G / (G - 1)
    return b[1:], b[1:] / np.sqrt(np.diag(V)[1:]), b[0]


def self_test():
    rng = np.random.default_rng(0)
    x = rng.normal(size=(2000, 2))
    y = 0.5 * x[:, 0] + rng.normal(size=2000) * 0.1
    b, t, _ = ols(x, y, np.arange(2000) // 4)
    assert abs(b[0] - 0.5) < 0.02 and abs(b[1]) < 0.02 and t[0] > 50, (b, t)


def trades_with_features(p, d, disp, kvol):
    C, O, V = (pd.DataFrame(d[k], index=p.dates, columns=p.codes) for k in ('C', 'O', 'V'))
    feats = {'chg': p.ret, 'gap': O / C.shift(1) - 1, 'lvr': np.log((V / V.shift(1)).clip(0.05, 50)),
             'lmcap': np.log(p.mcap), 'r20': C / C.shift(20) - 1, 'r60': C / C.shift(60) - 1,
             'ext': pd.DataFrame(d['ext'], index=p.dates, columns=p.codes)}
    out = []
    for label, (a, b) in (('탐색', SEARCH), ('검증', VALID)):
        days = np.where((p.dates >= a) & (p.dates <= b))[0]
        _, trades = simulate(days, d, 'D', 'P')
        t = pd.DataFrame(trades, columns=['ret', 'held', 'why', 'trig', 'entry', 'code'])
        t['period'] = label
        day, code = p.dates[t['entry'].to_numpy()], p.codes[t['code'].to_numpy()]
        for k, w in feats.items():
            t[k] = w.stack(future_stack=True).reindex(list(zip(day, code))).to_numpy()
        t['kvol'], t['disp'] = kvol.reindex(day).to_numpy(), disp.reindex(day).to_numpy()
        t['regime'] = [int(d['reg'][i]) for i in t['entry']]
        t['day'] = day
        out.append(t)
    t = pd.concat(out, ignore_index=True)
    for i, k in enumerate(KR):
        if i != 3:
            t[f'국면_{k}'] = (t['regime'] == i).astype(float)
    for i, k in enumerate(TRIGGERS):
        t[f'트리거_{k}'] = (t['trig'] == i).astype(float)
    return t.replace([np.inf, -np.inf], np.nan)


def fit(t, cols, mu, sd):
    z = ((t[cols] - mu) / sd).fillna(0).to_numpy()
    return ols(z, t['ret'].to_numpy(), t['day'].to_numpy())


def main():
    self_check()
    self_test()
    p = load_panel('2011-01-01', VALID[1])
    d = build(p)
    kvol = p.kospi.pct_change().rolling(20).std()
    t = trades_with_features(p, d, dispersion(p), kvol)
    trig_cols = [f'트리거_{k}' for k in TRIGGERS if k != '시총 대비 자금' and t[f'트리거_{k}'].sum() >= 30]
    cols = STOCK + MARKET + REG + trig_cols
    s, v = t[t['period'] == '탐색'].dropna(subset=STOCK + MARKET), t[t['period'] == '검증'].dropna(subset=STOCK + MARKET)
    print(f'거래 탐색 {len(s)}건 ({s["day"].nunique()}일), 검증 {len(v)}건 ({v["day"].nunique()}일), 거래당 {s["ret"].mean():+.2%} / {v["ret"].mean():+.2%}')

    print('\n1 단변량 순위 상관 (탐색 / 검증)')
    for c in STOCK + MARKET:
        print(f'  {c:<6}{s[c].corr(s["ret"], "spearman"):+.3f} / {v[c].corr(v["ret"], "spearman"):+.3f}')
    for c in REG + trig_cols:
        a, b = s[s[c] == 1]['ret'], v[v[c] == 1]['ret']
        print(f'  {c:<16} 탐색 {len(a)}건 {a.mean():+.2%} / 검증 {len(b)}건 {b.mean():+.2%}')

    mu, sd = s[cols].mean(), s[cols].std().replace(0, 1)
    bs, ts, b0 = fit(s, cols, mu, sd)
    bv, tv, _ = fit(v, cols, mu, sd)
    print('\n2 다변량 (표준화 계수 = 특징 1 표준편차당 거래 수익, t는 매수일로 묶음)')
    print('  특징              탐색 계수    t     검증 계수    t    이유로 인정')
    reasons = []
    for c, x, y, xv, yv in zip(cols, bs, ts, bv, tv):
        ok = abs(y) >= 2.5 and np.sign(x) == np.sign(xv) and abs(yv) >= 2
        reasons += [c] if ok else []
        print(f'  {c:<16}{x:>+9.2%}{y:>7.1f}{xv:>+11.2%}{yv:>7.1f}    {"예" if ok else ""}')
    print('  이유로 인정된 특징:', ', '.join(reasons) or '없음')

    score = ((v[cols] - mu) / sd).fillna(0).to_numpy() @ bs + b0
    ic = pd.Series(score).corr(v['ret'].reset_index(drop=True), 'spearman')
    q = pd.qcut(score, 3, labels=['하위', '중간', '상위'])
    by = v['ret'].reset_index(drop=True).groupby(q, observed=True).agg(['size', 'mean'])
    print(f'\n3 검증: 탐색 모형 점수와 검증 수익 순위 상관 {ic:+.3f}')
    print('  ' + ' / '.join(f'{k} {int(r["size"])}건 {r["mean"]:+.2%}' for k, r in by.iterrows()))
    print(f'  판정: {"모형이 검증 구간에서도 통함" if ic > 0 and by.loc["상위", "mean"] > by.loc["하위", "mean"] else "모형이 검증 구간에서 안 통함"}')

    if len(sys.argv) > 1:
        live = pd.read_csv(sys.argv[1])
        L = pd.DataFrame({'chg': live['chg'] / 100, 'gap': live['gap'] / 100, 'lvr': np.log(live['vr'].clip(0.05, 50)),
                          'lmcap': np.log(live['mcap'] * 1e12), 'r20': live['r20'] / 100, 'r60': live['r60'] / 100,
                          'ext': live['adr'] * np.sign(live['ma20'])})
        for i, k in enumerate(KR):
            if i != 3:
                L[f'국면_{k}'] = (live['regime'] == k).astype(float)
        lc = STOCK + REG
        b2, t2, c0 = fit(s, lc, mu[lc], sd[lc])
        sc = ((L[lc] - mu[lc]) / sd[lc]).fillna(0).to_numpy() @ b2 + c0
        out = live.assign(score=sc).sort_values('score', ascending=False)
        print(f'\n4 실전 28건: 과거 모형 점수와 실제 수익 순위 상관 {out["score"].corr(out["ret"], "spearman"):+.3f}')
        print('  ' + ', '.join(f'{n} {s_:+.2%}→{r:+.0%}' for n, s_, r in zip(out['name'], out['score'], out['ret'])))


if __name__ == '__main__':
    main()
