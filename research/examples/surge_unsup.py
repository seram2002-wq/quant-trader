"""급등주 거래에서 비지도로 '의미 있는 조합' 찾기: 연관 규칙 · 군집 · 주성분 (51절) — 2026-12-16

    python -m research.examples.surge_unsup

자료: research/notebooks/surge_data.trades() (24절 재현 거래, 탐색 2016 ~ 2019 · 검증 2020 ~ 2024)
특징: 15:00 매수 때 알 수 있는 것만 17개
    범주  trigger, size, regime
    숫자  chg gap lvr r20 r60 ext pbr ey kvol disp for_prev for_5d ins_prev ins_5d
    (매수일·다음 날 수급은 장 마감 뒤에야 알아서 뺌)
실행 전 확정 (결과 = 거래 수익 ret, 손절 비율은 참고):
  1 연관 규칙 (전수): 숫자는 탐색 구간 3분위로 낮음·중간·높음, 범주는 그대로 → 항목.
      서로 다른 특징 1 ~ 3개 조합을 전부. 탐색·검증 모두 거래의 3% 이상인 조합만
  2 군집 (전수): 숫자 특징 2 ~ 4개 조합 전부, 탐색 중앙값·IQR로 표준화(±3 자름), k-means k = 4 (탐색으로 학습).
      검증 거래는 가장 가까운 중심에 배정. 탐색·검증 모두 5% 이상인 군집만
  3 주성분: 숫자 14개 (빈 값은 탐색 중앙값), 탐색으로 학습, 성분 점수와 수익의 순위 상관
  검정: 그 조합(군집)에 든 거래 vs 나머지 평균 수익 차이, 매수일로 묶은 t
  '의미 있음': 탐색 |t| ≥ 4 (검정 수가 수천 개라 엄격하게), 검증 같은 부호 |t| ≥ 2.  주성분은 14개라 탐색 |t| ≥ 2.5
결과: data/research/surge_unsup_{rules,clusters,pca}.csv (탐색 t 순), 화면에 요약
"""
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd

from research.examples.surge_trigger_assoc import tstat

OUT = Path(__file__).resolve().parents[2] / 'data' / 'research'
CATS = ['trigger', 'size', 'regime']
NUMS = ['chg', 'gap', 'lvr', 'r20', 'r60', 'ext', 'pbr', 'ey', 'kvol', 'disp', 'for_prev', 'for_5d', 'ins_prev', 'ins_5d']
T_SEARCH, T_VALID, T_PCA = 4.0, 2.0, 2.5


def diff_t(y, x, day):
    """x(0/1) 거래와 나머지의 평균 수익 차이, 매수일로 묶은 t"""
    x = x.astype(float)
    if x.sum() < 2 or x.sum() > len(x) - 2:
        return np.nan, np.nan
    xd = x - x.mean()
    b = (xd * (y - y.mean())).sum() / (xd ** 2).sum()
    e = y - y.mean() - b * xd
    s = pd.Series(xd * e).groupby(day).sum().to_numpy()
    return b, b / (np.sqrt((s ** 2).sum()) / (xd ** 2).sum())


def ok(ts, tv, cut=T_SEARCH):
    return abs(ts) >= cut and abs(tv) >= T_VALID and np.sign(ts) == np.sign(tv)


def items(t, cuts):
    """{항목 이름: (특징, 0/1 배열)}"""
    out = {}
    for c in CATS:
        for v in sorted(t[c].dropna().unique()):
            out[f'{c}={v}'] = (c, (t[c] == v).to_numpy())
    for c in NUMS:
        lo, hi = cuts[c]
        x = t[c].to_numpy(float)
        for name, m in (('낮음', x <= lo), ('중간', (x > lo) & (x <= hi)), ('높음', x > hi)):
            out[f'{c}={name}'] = (c, m & ~np.isnan(x))
    return out


def rules(s, v):
    cuts = {c: tuple(s[c].quantile([1 / 3, 2 / 3])) for c in NUMS}
    Is, Iv = items(s, cuts), items(v, cuts)
    names = list(Is)
    ys, yv, ds, dv = s.ret.to_numpy(), v.ret.to_numpy(), s.entry.to_numpy(), v.entry.to_numpy()
    rows, n = [], 0
    for k in (1, 2, 3):
        for combo in combinations(names, k):
            if len({Is[c][0] for c in combo}) < k:
                continue
            ms = np.logical_and.reduce([Is[c][1] for c in combo])
            mv = np.logical_and.reduce([Iv[c][1] for c in combo])
            if ms.mean() < 0.03 or mv.mean() < 0.03:
                continue
            n += 1
            bs = ys[ms].mean() - ys[~ms].mean()
            rows.append({'조합': ' & '.join(combo), '특징 수': k, '탐색 건수': int(ms.sum()), '검증 건수': int(mv.sum()),
                         '탐색 평균': ys[ms].mean(), '검증 평균': yv[mv].mean(), '탐색 차이': bs,
                         '탐색 손절률': s.stop.to_numpy()[ms].mean(), '검증 손절률': v.stop.to_numpy()[mv].mean(), 'ms': ms, 'mv': mv})
    r = pd.DataFrame(rows)
    # 단순 t로 먼저 거른 뒤(속도), 상위만 매수일로 묶은 t를 계산
    se = r.apply(lambda x: np.sqrt(ys[x.ms].var() / x.ms.sum() + ys[~x.ms].var() / (~x.ms).sum()), axis=1)
    r['단순 t'] = r['탐색 차이'] / se
    top = r['단순 t'].abs() >= 2.5
    for i in r.index[top]:
        _, r.loc[i, '탐색 t'] = diff_t(ys, r.at[i, 'ms'], ds)
        r.loc[i, '검증 차이'], r.loc[i, '검증 t'] = diff_t(yv, r.at[i, 'mv'], dv)
    r['의미 있음'] = [ok(a, b) if top[i] else False for i, a, b in zip(r.index, r.get('탐색 t', np.nan), r.get('검증 t', np.nan))]
    return r.drop(columns=['ms', 'mv']).sort_values('단순 t', key=abs, ascending=False), n


def robust(s, v, cols):
    med, iqr = s[cols].median(), (s[cols].quantile(0.75) - s[cols].quantile(0.25)).replace(0, 1)
    f = lambda x: ((x[cols] - med) / iqr).clip(-3, 3)
    return f(s), f(v)


def clusters(s, v, k=4):
    from sklearn.cluster import KMeans
    rows = []
    for size in (2, 3, 4):
        for cols in combinations(NUMS, size):
            cols = list(cols)
            zs, zv = robust(s, v, cols)
            ks, kv = zs.notna().all(1).to_numpy(), zv.notna().all(1).to_numpy()
            km = KMeans(k, n_init=4, random_state=0).fit(zs[ks])
            ls, lv = km.labels_, km.predict(zv[kv])
            ys, yv = s.ret.to_numpy()[ks], v.ret.to_numpy()[kv]
            ds, dv = s.entry.to_numpy()[ks], v.entry.to_numpy()[kv]
            for g in range(k):
                ms, mv = ls == g, lv == g
                if ms.mean() < 0.05 or mv.mean() < 0.05:
                    continue
                bs, ts = diff_t(ys, ms, ds)
                bv, tv = diff_t(yv, mv, dv)
                center = ', '.join(f'{c} {x:+.1f}' for c, x in zip(cols, km.cluster_centers_[g]))
                rows.append({'특징': '+'.join(cols), '군집': g, '중심(표준화)': center, '탐색 건수': int(ms.sum()), '검증 건수': int(mv.sum()),
                             '탐색 평균': ys[ms].mean(), '검증 평균': yv[mv].mean(), '탐색 차이': bs, '탐색 t': ts,
                             '검증 차이': bv, '검증 t': tv, '의미 있음': ok(ts, tv)})
    r = pd.DataFrame(rows)
    return r.sort_values('탐색 t', key=abs, ascending=False), len(r)


def pca(s, v):
    from sklearn.decomposition import PCA
    zs, zv = robust(s, v, NUMS)
    zs, zv = zs.fillna(0), zv.fillna(0)                  # 빈 값 = 탐색 중앙값
    m = PCA().fit(zs)
    ps, pv = m.transform(zs), m.transform(zv)
    rows = []
    for i in range(len(NUMS)):
        bs, ts = tstat(ps[:, i], s.ret.to_numpy(), s.entry.to_numpy())
        bv, tv = tstat(pv[:, i], v.ret.to_numpy(), v.entry.to_numpy())
        load = pd.Series(m.components_[i], index=NUMS)
        top = ', '.join(f'{c} {x:+.2f}' for c, x in load.reindex(load.abs().sort_values(ascending=False).index[:4]).items())
        rows.append({'성분': f'PC{i + 1}', '설명 비율': m.explained_variance_ratio_[i], '주요 적재(상위 4)': top,
                     '탐색 상관': bs, '탐색 t': ts, '검증 상관': bv, '검증 t': tv, '의미 있음': ok(ts, tv, T_PCA)})
    return pd.DataFrame(rows)


def self_check():
    rng = np.random.default_rng(1)
    day = np.repeat(np.arange(400), 3)
    x = rng.random(1200) < 0.2
    y = rng.normal(0, 0.05, 1200) - 0.03 * x
    b, t = diff_t(y, x, day)
    assert abs(b + 0.03) < 0.01 and t < -4
    s = pd.DataFrame({c: rng.random(30) for c in NUMS} | {'trigger': 'a', 'size': '소형', 'regime': '횡보'})
    it = items(s, {c: (1 / 3, 2 / 3) for c in NUMS})
    assert all(it[f'{c}=낮음'][1].sum() + it[f'{c}=중간'][1].sum() + it[f'{c}=높음'][1].sum() == 30 for c in NUMS)


def main():
    self_check()
    from research.notebooks.surge_data import trades
    t = trades()
    s, v = t[t.period == '탐색'].reset_index(drop=True), t[t.period == '검증'].reset_index(drop=True)
    print(f'탐색 {len(s)}건 (평균 {s.ret.mean():+.2%}), 검증 {len(v)}건 (평균 {v.ret.mean():+.2%})')
    pd.set_option('display.width', 250); pd.set_option('display.max_colwidth', 70)
    fmt = {c: '{:+.2%}'.format for c in ('탐색 평균', '검증 평균', '탐색 차이', '검증 차이')}

    r, n = rules(s, v)
    r.to_csv(OUT / 'surge_unsup_rules.csv', index=False, encoding='utf-8-sig')
    print(f'\n1 연관 규칙: 조합 {n}개 검정, 의미 있음 {int(r["의미 있음"].sum())}개. 탐색 단순 t 상위 15')
    print(r.head(15)[['조합', '탐색 건수', '검증 건수', '탐색 평균', '검증 평균', '탐색 t', '검증 t', '탐색 손절률', '검증 손절률', '의미 있음']].to_string(index=False, formatters=fmt))

    c, n = clusters(s, v)
    c.to_csv(OUT / 'surge_unsup_clusters.csv', index=False, encoding='utf-8-sig')
    print(f'\n2 군집: 군집 {n}개 검정 (특징 조합 {sum(1 for k in (2, 3, 4) for _ in combinations(NUMS, k))}개 × k=4), 의미 있음 {int(c["의미 있음"].sum())}개. 탐색 t 상위 10')
    print(c.head(10)[['특징', '중심(표준화)', '탐색 건수', '검증 건수', '탐색 평균', '검증 평균', '탐색 t', '검증 t', '의미 있음']].to_string(index=False, formatters=fmt))

    pc = pca(s, v)
    pc.to_csv(OUT / 'surge_unsup_pca.csv', index=False, encoding='utf-8-sig')
    print(f'\n3 주성분 (의미 있음 {int(pc["의미 있음"].sum())}개)')
    print(pc.to_string(index=False, formatters={'설명 비율': '{:.0%}'.format}))


if __name__ == '__main__':
    main()
