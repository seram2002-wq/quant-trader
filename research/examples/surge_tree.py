"""급등주 손절을 얕은 의사결정나무로 예측해 거르기 (52절) — 2026-12-16

    python -m research.examples.surge_tree

51절(비지도)의 다음 단계. 실행 전 확정:
    자료   : 24절 재현 거래, 학습 = 탐색 2016 ~ 2019, 확인 = 검증 2020 ~ 2024 (검증은 한 번만 봄)
    정답   : 손절로 끝났나 (1/0)
    모델   : DecisionTreeClassifier(max_depth = 3, min_samples_leaf = 100), 빈 값은 나무가 직접 처리
    특징   : A = 15:00에 알 수 있는 17개 전부(범주는 0/1로 풀어서), B = 51절 PC2 구성 3개(r20, r60, pbr)
    거르기 : 탐색에서 손절 비율 ≥ 55%인 잎은 '사지 않음'
    인정   : 검증에서 (1) 손절 예측 AUC ≥ 0.55, 그리고 (2) 거른 거래의 평균 수익이 남긴 거래보다 낮고 매수일로 묶은 t ≤ −2
             (손절만 줄고 수익이 그대로면 쓸모없으므로 (2)가 핵심)
"""
import numpy as np
import pandas as pd

from research.examples.surge_unsup import CATS, NUMS, diff_t

SKIP = 0.55
MODELS = {'A 전부(17개)': None, 'B r20·r60·pbr': ['r20', 'r60', 'pbr']}


def design(t, cols=None):
    if cols is not None:
        return t[cols].astype(float)
    return pd.concat([t[NUMS].astype(float), pd.get_dummies(t[CATS], dtype=float)], axis=1)


def fit_tree(X, y):
    from sklearn.tree import DecisionTreeClassifier
    return DecisionTreeClassifier(max_depth=3, min_samples_leaf=100, random_state=0).fit(X, y)


def self_check():
    rng = np.random.default_rng(2)
    X = pd.DataFrame({'a': rng.random(1000), 'b': rng.random(1000)})
    y = (X.a > 0.7).astype(int)
    m = fit_tree(X, y)
    assert (m.predict(X) == y).mean() > 0.95


def main():
    self_check()
    from sklearn.metrics import roc_auc_score
    from sklearn.tree import export_text
    from research.notebooks.surge_data import trades
    t = trades()
    s, v = t[t.period == '탐색'].reset_index(drop=True), t[t.period == '검증'].reset_index(drop=True)
    print(f'탐색 {len(s)}건 손절 {s.stop.mean():.0%} 평균 {s.ret.mean():+.2%} | 검증 {len(v)}건 손절 {v.stop.mean():.0%} 평균 {v.ret.mean():+.2%}')
    for name, cols in MODELS.items():
        Xs = design(s, cols)
        Xv = design(v, cols).reindex(columns=Xs.columns, fill_value=0.0)
        m = fit_tree(Xs, s.stop)
        print(f'\n== {name}\n{export_text(m, feature_names=list(Xs.columns), show_weights=True, decimals=3)}')
        ls, lv = m.apply(Xs), m.apply(Xv)
        leaf = pd.DataFrame({'탐색 건수': pd.Series(ls).value_counts(), '탐색 손절': s.stop.groupby(ls).mean(),
                             '탐색 수익': s.ret.groupby(ls).mean(), '검증 건수': pd.Series(lv).value_counts(),
                             '검증 손절': v.stop.groupby(lv).mean(), '검증 수익': v.ret.groupby(lv).mean()}).sort_values('탐색 손절')
        leaf['거름'] = leaf['탐색 손절'] >= SKIP
        print(leaf.to_string(formatters={c: '{:.0%}'.format for c in ('탐색 손절', '검증 손절')}
                                       | {c: '{:+.2%}'.format for c in ('탐색 수익', '검증 수익')}))
        auc_s = roc_auc_score(s.stop, m.predict_proba(Xs)[:, 1])
        auc_v = roc_auc_score(v.stop, m.predict_proba(Xv)[:, 1])
        skip_s = np.isin(ls, leaf.index[leaf['거름']])
        skip_v = np.isin(lv, leaf.index[leaf['거름']])
        bv, tv = diff_t(v.ret.to_numpy(), skip_v, v.entry.to_numpy())
        bs, ts = diff_t(s.ret.to_numpy(), skip_s, s.entry.to_numpy())
        print(f'AUC 탐색 {auc_s:.3f} / 검증 {auc_v:.3f}')
        print(f'거른 거래 탐색 {skip_s.mean():.0%} (거름 {s.ret[skip_s].mean():+.2%} vs 남김 {s.ret[~skip_s].mean():+.2%}, 차이 t {ts:+.1f})')
        if skip_v.any():
            print(f'          검증 {skip_v.mean():.0%} (거름 {v.ret[skip_v].mean():+.2%} vs 남김 {v.ret[~skip_v].mean():+.2%}, 차이 {bv:+.2%}, t {tv:+.1f})'
                  f'  손절 {v.stop[skip_v].mean():.0%} vs {v.stop[~skip_v].mean():.0%}')
        print('인정:', '예' if auc_v >= 0.55 and skip_v.any() and bv < 0 and tv <= -2 else '아니요')


if __name__ == '__main__':
    main()
