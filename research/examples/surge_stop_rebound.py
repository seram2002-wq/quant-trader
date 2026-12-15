"""급등주 −7% 손절 뒤 반등이 잦은가, 시총 크기별로 (42절) — 2026-12-15

    python -m research.examples.surge_stop_rebound

24절 일봉 재현(프리즘 혼합 × 프리즘대로, −7% 고정) 거래 중 손절로 끝난 거래만. 봉인 전 구간만.
손절일 뒤 5·10·20거래일 안에 종가가 매수가를 한 번이라도 회복했나, 그리고 손절하지 않고 그날까지 들고 있었다면의 수익(비용 전, 매수가 대비).
비교: 손절 실제 수익(비용 전 약 −7.5%). 시총 3등분은 손절 거래 안에서 매수일 시총으로 (구간별)
"""
import numpy as np
import pandas as pd

from research.data import load_panel
from research.evaluate import SEARCH, VALID
from research.examples.surge_prism import build, simulate

HS = (5, 10, 20)


def after(C, entry, out, c, h):
    """손절일(out) 뒤 h일 안 회복 여부, h일 뒤 종가 ÷ 매수가 − 1 (자료가 끝나면 NaN)"""
    ref = C[entry, c]
    if out + h >= len(C):
        return np.nan, np.nan
    path = C[out + 1:out + h + 1, c]
    last = path[~np.isnan(path)]
    if not len(last):
        return np.nan, np.nan
    return float(np.nanmax(path) >= ref), last[-1] / ref - 1


def self_check():
    C = np.array([[100.], [92], [95], [101], [90], [99]])
    rec, r = after(C, 0, 1, 0, 2)
    assert rec == 1.0 and abs(r - 0.01) < 1e-12
    rec, r = after(C, 0, 1, 0, 1)
    assert rec == 0.0 and abs(r + 0.05) < 1e-12


def main():
    self_check()
    p = load_panel('2011-01-01', VALID[1])
    d = build(p)
    C = d['C']
    mc = p.mcap.to_numpy()
    rows = []
    for label, (a, b) in (('탐색', SEARCH), ('검증', VALID)):
        days = np.where((p.dates >= a) & (p.dates <= b))[0]
        _, trades = simulate(days, d, 'D', 'P')
        for ret, held, why, _, e, c in trades:
            if why != '손절':
                continue
            r = {'period': label, 'mcap': mc[e, c], 'stop_ret': ret}
            for h in HS:
                r[f'rec{h}'], r[f'hold{h}'] = after(C, e, e + held, c, h)
            rows.append(r)
    t = pd.DataFrame(rows)
    t['size'] = t.groupby('period')['mcap'].transform(lambda x: pd.qcut(x, 3, labels=['작음', '중간', '큼']))
    pd.set_option('display.width', 200)
    for label in ('탐색', '검증'):
        s = t[t.period == label]
        print(f'\n== {label}: 손절 {len(s)}건, 손절 실제 수익(비용 뒤) 평균 {s.stop_ret.mean():+.1%}')
        g = s.groupby('size', observed=True)
        out = pd.DataFrame({'건수': g.size(), '시총 중앙(억)': (g['mcap'].median() / 1e8).round(0)})
        for h in HS:
            out[f'{h}일 안 회복'] = g[f'rec{h}'].mean().map('{:.0%}'.format)
        for h in HS:
            out[f'{h}일 들고 있었다면'] = g[f'hold{h}'].mean().map('{:+.1%}'.format)
        tot = {'건수': len(s), '시총 중앙(억)': round(s.mcap.median() / 1e8)}
        tot.update({f'{h}일 안 회복': f"{s[f'rec{h}'].mean():.0%}" for h in HS})
        tot.update({f'{h}일 들고 있었다면': f"{s[f'hold{h}'].mean():+.1%}" for h in HS})
        out.loc['전체'] = tot
        print(out.to_string())


if __name__ == '__main__':
    main()
