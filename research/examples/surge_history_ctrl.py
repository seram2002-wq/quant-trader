"""55절 '과거 급등 뒤 급락 비율'이 종목 변동성을 통제해도 남나 (56절) — 2026-12-16

    python -m research.examples.surge_history_ctrl

실행 전 확정:
    거래·이력은 55절과 같음 (research/examples/surge_history.py)
    통제 변수 (매수일 종가까지): ADR(build의 adr), 60일 일별 수익률 표준편차, MAX(최근 21일 중 최대 하루 상승률, Bali 외 2011), 시총(로그)
    모델 : 거래 수익 = 급락 비율 + 통제 변수, 모두 기간 안 순위(0 ~ 1)로 바꿈, 매수일로 묶은 표준오차
    인정 : 급락 비율 계수가 두 구간 음수, 탐색 t ≤ −2.5, 검증 t ≤ −2
    덧붙여: 변동성(60일 표준편차) 3분위 안에서 급락 비율 높음 vs 나머지 거래 수익 (탐색 3분위 경계)
"""
import numpy as np
import pandas as pd
import statsmodels.api as sm

from research.data import load_panel
from research.examples.surge_history import PERIODS, VALID, history, trigger_outcomes
from research.examples.surge_prism import build, simulate

CTRL = ['adr', 'vol60', 'max21', 'lmcap']


def fit(x, cols):
    X = sm.add_constant(x[cols].rank(pct=True))
    return sm.OLS(x.ret, X).fit(cov_type='cluster', cov_kwds={'groups': x.entry.factorize()[0]})


def self_check():
    rng = np.random.default_rng(3)
    n = 2000
    v = rng.random(n)
    x = pd.DataFrame({'entry': np.repeat(np.arange(500), 4), 'vol': v, 'drop': v + rng.normal(0, 0.3, n)})
    x['ret'] = -0.05 * v + rng.normal(0, 0.02, n)                    # 수익은 변동성만의 함수
    alone, both = fit(x, ['drop']), fit(x, ['drop', 'vol'])
    assert alone.tvalues['drop'] < -5 and abs(both.tvalues['drop']) < 3


def main():
    self_check()
    p = load_panel('2012-06-01', VALID[1])
    d = build(p)
    C, L = d['C'], d['L']
    ex, drop = trigger_outcomes(C, L, p.kospi.to_numpy(), ~np.isnan(d['comp']))
    vol60 = p.ret.rolling(60, min_periods=40).std().to_numpy()
    max21 = p.ret.rolling(21, min_periods=15).max().to_numpy()
    lmcap = np.log(p.mcap.to_numpy())
    rows = []
    for label, (a, b) in PERIODS.items():
        days = np.where((p.dates >= pd.Timestamp(a)) & (p.dates <= pd.Timestamp(b)))[0]
        for r, held, why, _, e, c in simulate(days, d, 'D', 'P')[1]:
            rows.append({'period': label, 'entry': p.dates[e], 'ret': r, 'stop': float(why == '손절'),
                         'adr': d['adr'][e, c], 'vol60': vol60[e, c], 'max21': max21[e, c], 'lmcap': lmcap[e, c], **history(ex, drop, e, c)})
    t = pd.DataFrame(rows).replace([np.inf, -np.inf], np.nan)

    print('급락 비율과 통제 변수의 순위 상관 (탐색)')
    s = t[t.period == '탐색']
    print(s[['hist_drop'] + CTRL].corr('spearman').loc['hist_drop', CTRL].round(2).to_string())

    print(f'\n{"모델":<28}{"탐색 계수 (t)":<20}{"검증 계수 (t)":<20}')
    res = {}
    for name, cols in (('급락 비율만', ['hist_drop']), ('+ ADR', ['hist_drop', 'adr']), ('+ 60일 변동성', ['hist_drop', 'vol60']),
                       ('+ MAX', ['hist_drop', 'max21']), ('+ 통제 4개 전부', ['hist_drop'] + CTRL)):
        cells = []
        for label in PERIODS:
            x = t[t.period == label].dropna(subset=['hist_drop'] + CTRL)
            m = fit(x, cols)
            res[(name, label)] = m.tvalues['hist_drop']
            cells.append(f'{m.params["hist_drop"]:+.2%} ({m.tvalues["hist_drop"]:+.1f})')
        print(f'{name:<28}{cells[0]:<20}{cells[1]:<20}')
    ts, tv = res[('+ 통제 4개 전부', '탐색')], res[('+ 통제 4개 전부', '검증')]
    print('인정 (통제 4개 전부):', '예' if ts <= -2.5 and tv <= -2 else '아니요')
    m = fit(t[t.period == '검증'].dropna(subset=['hist_drop'] + CTRL), ['hist_drop'] + CTRL)
    print('\n검증 통제 계수 (t):', ', '.join(f'{c} {m.params[c]:+.2%} ({m.tvalues[c]:+.1f})' for c in CTRL))

    print('\n변동성 3분위 안에서: 급락 비율 높음(탐색 위 3분의 1) vs 나머지 거래 수익')
    vcut = s.vol60.quantile([1 / 3, 2 / 3]).to_numpy()
    dcut = s.hist_drop.quantile(2 / 3)
    t['v'] = pd.cut(t.vol60, [-np.inf, *vcut, np.inf], labels=['변동성 낮음', '중간', '높음'])
    t['hi'] = np.where(t.hist_drop.isna(), np.nan, (t.hist_drop > dcut).astype(float))
    g = t.dropna(subset=['hi', 'v']).groupby(['v', 'period', 'hi'], observed=True).ret.agg(['size', 'mean']).unstack('hi')
    g.columns = [f'{a}_{"급락 높음" if b else "나머지"}' for a, b in g.columns]
    print(g.to_string(float_format=lambda v: f'{v:+.4f}'))


if __name__ == '__main__':
    main()
