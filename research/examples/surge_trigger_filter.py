"""40절 특징으로 트리거별 거르기를 하면 무엇이 걸러지나 (43절, 측정만) — 2026-12-15

    python -m research.examples.surge_trigger_filter

24절 재현 거래(트리거 전부 hits), 봉인 전 구간만. 구간별 전체 거래 3분위로 자른 뒤 트리거마다
    거르는 쪽: 60일 수익 상위 1/3, 20일 수익 상위 1/3, PBR 상위 1/3, 시총 하위 1/3
걸러진 거래 / 남은 거래의 거래 수, 손절 비율, 거래당 수익, +10% 이상 크게 이긴 거래 비율.
규칙 후보가 아니라 '걸러지는 것'을 세는 측정. 거래당 수익(비용 뒤)은 시뮬레이터 그대로
"""
import numpy as np
import pandas as pd

from research.data import load_panel
from research.evaluate import VALID
from research.examples.surge_factors import trades_with_features
from research.examples.surge_leader_dispersion import dispersion
from research.examples.surge_prism import TRIGGERS, build

RULES = [('r60', '60일 수익 상위', 'top'), ('r20', '20일 수익 상위', 'top'), ('pbr', 'PBR 상위', 'top'), ('lmcap', '시총 하위', 'bottom')]


def drop_mask(x, side):
    q = x.quantile(2 / 3) if side == 'top' else x.quantile(1 / 3)
    return (x > q) if side == 'top' else (x < q)


def self_check():
    x = pd.Series(np.arange(9.0))
    assert drop_mask(x, 'top').sum() == 3 and drop_mask(x, 'bottom').sum() == 3


def main():
    self_check()
    p = load_panel('2011-01-01', VALID[1])
    d = build(p)
    t = trades_with_features(p, d, dispersion(p), p.kospi.pct_change().rolling(20).std())
    key = list(zip(t['day'], p.codes[t['code'].to_numpy()]))
    t['pbr'] = p.krx['pbr'].where(p.krx['pbr'] > 0).stack(future_stack=True).reindex(key).to_numpy()
    t['stop'] = t['why'].str.startswith('손절')
    t['big'] = t['ret'] >= 0.10
    hits = d['hits'][:, t['entry'].to_numpy(), t['code'].to_numpy()].T
    for f, _, side in RULES:
        t['drop_' + f] = t.groupby('period')[f].transform(lambda x: drop_mask(x, side))
    desc = lambda s: f"{len(s):>4}건 손절 {s['stop'].mean():3.0%} 거래당 {s['ret'].mean():+.2%} 대박 {s['big'].mean():3.0%}"
    rows = []
    for i, trig in enumerate(TRIGGERS):
        for label in ('탐색', '검증'):
            base = t[hits[:, i] & (t['period'] == label).to_numpy()]
            if len(base) < 30:
                continue
            print(f'\n[{trig}] {label}  전체 {desc(base)}')
            for f, name, _ in RULES:
                m = base['drop_' + f].astype(bool)
                gone, kept = base[m], base[~m]
                share_big = gone['big'].sum() / max(base['big'].sum(), 1)
                print(f'   {name:<9} 걸러짐 {desc(gone)} | 남음 {desc(kept)} | 대박 중 걸러진 몫 {share_big:3.0%}')
                rows.append({'trigger': trig, 'period': label, 'rule': name, 'n_gone': len(gone), 'ret_gone': gone['ret'].mean(),
                             'ret_kept': kept['ret'].mean(), 'ret_all': base['ret'].mean(), 'big_share_gone': share_big,
                             'stop_gone': gone['stop'].mean(), 'stop_kept': kept['stop'].mean()})
    r = pd.DataFrame(rows)
    r.to_csv('data/research/surge_trigger_filter.csv', index=False, encoding='utf-8-sig')
    w = r.pivot_table(index=["trigger", "rule"], columns="period", values=["ret_all", "ret_kept"])
    w.columns = [f"{a}_{b}" for a, b in w.columns]
    w['개선_탐색'] = w['ret_kept_탐색'] - w['ret_all_탐색']
    w['개선_검증'] = w['ret_kept_검증'] - w['ret_all_검증']
    both = w[(w['개선_탐색'] > 0) & (w['개선_검증'] > 0)]
    print(f"\n거르면 거래당 수익이 두 구간 다 나아지는 조합: {len(both)} / {len(w)}")
    print(both[['ret_kept_탐색', 'ret_kept_검증', '개선_탐색', '개선_검증']].round(4).to_string())


if __name__ == '__main__':
    main()
