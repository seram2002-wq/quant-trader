"""급등주 갈림길 비교: 초반이 같았는데 손절된 거래와 익절된 거래는 갈림길 날 무엇이 달랐나 (47절) — 2026-12-15

    python -m research.examples.surge_branch

24절 재현 거래(프리즘 혼합 × 프리즘대로), 봉인 전 구간만. 실행 전 확정:
    A 갈림길 : 종가가 매수가 +3% 이상이 된 뒤 처음으로 종가가 전날보다 내린 날 (아직 매수가 위)
    B 갈림길 : +3%를 찍기 전에 종가가 매수가 −3% 이하가 된 첫날
    결과     : 나쁨 = 손절로 끝남, 좋음 = 수익 > 0으로 끝남 (나머지는 뺌). 갈림길 날 이미 팔린 거래는 뺌
    특징 (갈림길 날 종가까지): 거래량 ÷ 20일 평균, 종가 위치 (종가−저가)/(고가−저가), 그날 종목 등락, 그날 코스피 등락,
          그날 업종 평균 등락(시총 5000억 이상), 종목 − 업종, 급등일 시가 대비 종가(돌파 가격 지킴), 매수 뒤 며칠째
    인정 : 좋음 − 나쁨 평균 차이의 t가 탐색 |t| ≥ 2.5, 검증 같은 부호 |t| ≥ 2
"""
import numpy as np
import pandas as pd

from research.data import load_panel
from research.evaluate import SEARCH, VALID
from research.examples.surge_prism import build, simulate

FEATS = {'vol': '거래량 ÷ 20일 평균', 'cloc': '종가 위치', 'chg': '종목 등락', 'mkt': '코스피 등락', 'sec': '업종 등락',
         'rel': '종목 − 업종', 'hold': '급등일 시가 대비', 'age': '매수 뒤 며칠째'}


def branch_day(C, e, x, c, kind):
    """갈림길 날 번호 (없으면 None). e 매수일, x 매도일"""
    ref, up = C[e, c], False
    for t in range(e + 1, x):
        if kind == 'B':
            if C[t, c] >= ref * 1.03:
                return None
            if C[t, c] <= ref * 0.97:
                return t
        else:
            if up and C[t, c] < C[t - 1, c] and C[t, c] > ref:
                return t
            up = up or C[t, c] >= ref * 1.03
    return None


def self_check():
    C = np.array([[100.], [104], [103], [90]])
    assert branch_day(C, 0, 3, 0, 'A') == 2 and branch_day(C, 0, 3, 0, 'B') is None
    C = np.array([[100.], [96], [90]])
    assert branch_day(C, 0, 2, 0, 'B') == 1


def welch(a, b):
    a, b = a[~np.isnan(a)], b[~np.isnan(b)]
    return a.mean() - b.mean(), (a.mean() - b.mean()) / np.sqrt(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b))


def main():
    self_check()
    p = load_panel('2011-01-01', VALID[1])
    d = build(p)
    O, H, L, C, V, VMA = d['O'], d['H'], d['L'], d['C'], d['V'], d['VMA']
    ret = p.ret.to_numpy()
    kret = p.kospi.pct_change().to_numpy()
    big = (p.eligible & (p.mcap >= 5e11)).to_numpy()
    sec_of = pd.Series(p.sector).reindex(p.codes).fillna('?').to_numpy()
    secs = sorted(set(sec_of))
    sec_ret = np.full_like(ret, np.nan)
    for s in secs:
        cols = sec_of == s
        r = np.where(big[:, cols], ret[:, cols], np.nan)
        m = np.nanmean(np.where(np.isnan(r).all(1)[:, None], 0, r), axis=1)
        sec_ret[:, cols] = m[:, None]
    res = {}
    for label, (a, b) in (('탐색', SEARCH), ('검증', VALID)):
        days = np.where((p.dates >= a) & (p.dates <= b))[0]
        _, trades = simulate(days, d, 'D', 'P')
        for kind in ('A', 'B'):
            rows = []
            for r_, held, why, _, e, c in trades:
                x = e + held
                t = branch_day(C, e, x, c, kind)
                if t is None:
                    continue
                out = 'bad' if why == '손절' else ('good' if r_ > 0 else None)
                if out is None:
                    continue
                rng = H[t, c] - L[t, c]
                rows.append({'out': out, 'vol': V[t, c] / VMA[t - 1, c] if VMA[t - 1, c] > 0 else np.nan,
                             'cloc': (C[t, c] - L[t, c]) / rng if rng > 0 else np.nan, 'chg': ret[t, c], 'mkt': kret[t],
                             'sec': sec_ret[t, c], 'rel': ret[t, c] - sec_ret[t, c], 'hold': C[t, c] / O[e, c] - 1, 'age': t - e})
            res[(label, kind)] = pd.DataFrame(rows)
    for kind, title in (('A', 'A: +3% 찍은 뒤 첫 하락일'), ('B', 'B: +3% 전에 −3% 닿은 날')):
        print(f'\n== {title}')
        for label in ('탐색', '검증'):
            t = res[(label, kind)]
            print(f'   {label}: 좋음 {int((t.out == "good").sum())}건 / 나쁨 {int((t.out == "bad").sum())}건')
        print(f'   {"특징":<14} {"탐색 좋음 / 나쁨 (t)":<36} {"검증 좋음 / 나쁨 (t)":<36}')
        for f, name in FEATS.items():
            cells, ts = [], []
            for label in ('탐색', '검증'):
                t = res[(label, kind)]
                g, bd = t[t.out == 'good'][f].to_numpy(float), t[t.out == 'bad'][f].to_numpy(float)
                diff, tv = welch(g, bd)
                ts.append(tv)
                fmt = '{:.2f}' if f in ('vol', 'cloc', 'age') else '{:+.2%}'
                cells.append(f'{fmt.format(np.nanmean(g))} / {fmt.format(np.nanmean(bd))} ({tv:+.1f})')
            ok = abs(ts[0]) >= 2.5 and abs(ts[1]) >= 2 and np.sign(ts[0]) == np.sign(ts[1])
            print(f'   {name:<14} {cells[0]:<36} {cells[1]:<36} {"← 차이 있음" if ok else ""}')


if __name__ == '__main__':
    main()
