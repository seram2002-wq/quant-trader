"""급등주 트리거에 걸린 날 종가에 사서 그냥 들고 있으면? 매도 규칙 없이 (46절) — 2026-12-15

    python -m research.examples.surge_forward

24절 트리거(각자 그날 상위 10종목)에 걸린 종목 × 날. 그날 종가 → h거래일 뒤 종가 (h = 1, 3, 5, 10, 20), 비용 전.
비교 기준: 같은 날 같은 범위(24절 공통 범위: 보통주, 거래대금 100억·시총 5000억 이상, 등락 ±15%) 모든 종목의 같은 기간 평균 수익
'초과' = 트리거 종목 − 범위 평균. 같은 날 여러 트리거에 걸리면 종목 하나로 (트리거별 표에서는 각 트리거에 한 번씩)
t값은 날짜별 평균 초과수익의 시계열로 (h일 겹침 보정 없이 h ≥ 3은 과대 → 참고만)
"""
import numpy as np
import pandas as pd

from research.data import load_panel
from research.evaluate import SEARCH, VALID
from research.examples.surge_prism import TRIGGERS, build

HS = (1, 3, 5, 10, 20)


def fwd(C, h):
    out = np.full_like(C, np.nan)
    out[:-h] = C[h:] / C[:-h] - 1
    return out


def self_check():
    C = np.array([[100.], [110], [121]])
    f = fwd(C, 1)
    assert abs(f[0, 0] - 0.1) < 1e-12 and np.isnan(f[2, 0])


def main():
    self_check()
    p = load_panel('2011-01-01', VALID[1])
    d = build(p)
    C = d['C']
    A, M = p.amount.to_numpy(), p.mcap.to_numpy()
    base = (p.eligible.to_numpy() & (A >= 1e10) & (M >= 5e11) & (np.abs(p.ret.to_numpy()) <= 0.15) & (d['V'] > 0))
    hits = d['hits']
    anyhit = hits.any(axis=0)
    for label, (a, b) in (('탐색', SEARCH), ('검증', VALID)):
        rows = np.where((p.dates >= a) & (p.dates <= b))[0]
        print(f'\n== {label} {a[:4]}~{b[:4]}: 트리거 종목 하루 평균 {anyhit[rows].sum(1).mean():.0f}개, 범위 {base[rows].sum(1).mean():.0f}개')
        print('   보유일 | 트리거 종목 평균 | 범위 평균 | 초과 | 초과 t | 초과 > 0 날 비율 | 왕복 비용 0.33% 뒤 초과')
        for h in HS:
            F = fwd(C, h)[rows]
            hit, bs = anyhit[rows] & ~np.isnan(F), base[rows] & ~np.isnan(F)
            m_hit = np.array([F[i][hit[i]].mean() if hit[i].any() else np.nan for i in range(len(rows))])
            m_base = np.array([F[i][bs[i]].mean() if bs[i].any() else np.nan for i in range(len(rows))])
            ex = m_hit - m_base
            ok = ~np.isnan(ex)
            t = ex[ok].mean() / (ex[ok].std() / np.sqrt(ok.sum()))
            print(f'   {h:>3}일 | {np.nanmean(m_hit):+.2%} | {np.nanmean(m_base):+.2%} | {np.nanmean(ex):+.2%} | {t:+.1f} | {(ex[ok] > 0).mean():.0%} | {np.nanmean(ex) - 0.0033:+.2%}')
        print('   트리거별 초과 (1일 / 5일 / 20일):')
        for k, name in enumerate(TRIGGERS):
            line = []
            for h in (1, 5, 20):
                F = fwd(C, h)[rows]
                hk, bs = hits[k][rows] & ~np.isnan(F), base[rows] & ~np.isnan(F)
                ex = [F[i][hk[i]].mean() - F[i][bs[i]].mean() for i in range(len(rows)) if hk[i].any() and bs[i].any()]
                line.append(f'{np.mean(ex):+.2%}' if ex else '  -  ')
            print(f'     {name:<9} {" / ".join(line)}')


if __name__ == '__main__':
    main()
