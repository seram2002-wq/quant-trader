"""종목의 과거 행동 이력으로 급등주 거래 가르기: '급등 뒤 이어지는 종목'이 따로 있나 (55절) — 2026-12-16

    python -m research.examples.surge_history

24절 재현 거래, 탐색 2016 ~ 2019 · 검증 2020 ~ 2024. 실행 전 확정:
    트리거 날 = 그 종목에 급등 트리거가 하나라도 걸린 날 (d['comp']가 있는 날, 실제로 샀는지와 무관)
    트리거 날의 결과 (10거래일 뒤까지):
        이어짐 = 10일 뒤 종가 수익 − 같은 기간 코스피 수익 > 0
        급락   = 10일 안에 저가가 그날 종가 대비 −7% 이하 (손절선)
    이력 특징 (거래의 매수일 e 기준, 결과가 확정된 e − 10일 이전, 최근 3년 안의 트리거 날만, 최소 3번):
        hist_n 횟수, hist_up 이어짐 비율, hist_ex 초과 수익 평균, hist_drop 급락 비율
    검정 : 특징과 거래 수익·손절의 순위 상관, 매수일로 묶은 t. 인정 = 탐색 |t| ≥ 2.5, 검증 같은 부호 |t| ≥ 2
    덧붙여: 두 구간에 모두 거래된 종목에서 '종목별 평균 수익'의 두 구간 순위 상관 (종목 고유 성질이 있다면 양수)
"""
import numpy as np
import pandas as pd

from research.data import load_panel
from research.evaluate import VALID
from research.examples.surge_prism import build, simulate
from research.examples.surge_trigger_assoc import tstat

PERIODS = {'탐색': ('2016-01-01', '2019-12-31'), '검증': VALID}
H, LOOK, MIN_N, STOP = 10, 756, 3, 0.07
FEATS = ['hist_n', 'hist_up', 'hist_ex', 'hist_drop']


def trigger_outcomes(C, L, kidx, trig):
    """트리거 날마다 (10일 초과 수익, 급락 여부). 10일이 안 지난 날은 nan"""
    T = len(C)
    ex = np.full(C.shape, np.nan)
    drop = np.full(C.shape, np.nan)
    for t in range(T - H):
        cs = np.where(trig[t])[0]
        if not len(cs):
            continue
        ex[t, cs] = C[t + H, cs] / C[t, cs] - 1 - (kidx[t + H] / kidx[t] - 1)
        low = np.nanmin(L[t + 1:t + H + 1, cs], axis=0)
        drop[t, cs] = (low <= C[t, cs] * (1 - STOP)).astype(float)
    return ex, drop


def history(ex, drop, e, c):
    """매수일 e 전, 결과가 확정된 트리거 날들의 이력"""
    lo, hi = max(0, e - LOOK), e - H
    x, dr = ex[lo:hi, c], drop[lo:hi, c]
    ok = ~np.isnan(x)
    if ok.sum() < MIN_N:
        return {k: np.nan for k in FEATS} | {'hist_n': int(ok.sum())}
    return {'hist_n': int(ok.sum()), 'hist_up': (x[ok] > 0).mean(), 'hist_ex': x[ok].mean(), 'hist_drop': dr[ok].mean()}


def self_check():
    C = np.array([[100.], [101], [102], [103], [104], [105], [106], [107], [108], [109], [110], [111], [112]])
    L = C * 0.99
    k = np.ones(13)
    trig = np.zeros((13, 1), bool); trig[0] = trig[1] = True
    ex, drop = trigger_outcomes(C, L, k, trig)
    assert abs(ex[0, 0] - 0.10) < 1e-12 and drop[0, 0] == 0 and np.isnan(ex[5, 0])
    h = history(ex, drop, 13, 0)
    assert h['hist_n'] == 2 and np.isnan(h['hist_up'])


def main():
    self_check()
    p = load_panel('2012-06-01', VALID[1])
    d = build(p)
    C, L = d['C'], d['L']
    trig = ~np.isnan(d['comp'])
    ex, drop = trigger_outcomes(C, L, p.kospi.to_numpy(), trig)
    rows = []
    for label, (a, b) in PERIODS.items():
        days = np.where((p.dates >= pd.Timestamp(a)) & (p.dates <= pd.Timestamp(b)))[0]
        _, trades = simulate(days, d, 'D', 'P')
        for r, held, why, _, e, c in trades:
            rows.append({'period': label, 'entry': p.dates[e], 'code': p.codes[c], 'ret': r, 'stop': float(why == '손절'),
                         **history(ex, drop, e, c)})
    t = pd.DataFrame(rows)
    for label in PERIODS:
        x = t[t.period == label]
        print(f'{label}: 거래 {len(x)}건, 이력 있는 거래 {x.hist_up.notna().mean():.0%} (트리거 이력 중앙값 {x.hist_n.median():.0f}번)')

    print(f'\n{"특징":<10}{"결과":<8}{"탐색 상관 (t)":<18}{"검증 상관 (t)":<18}')
    for f in FEATS:
        for out in ('ret', 'stop'):
            cells, ts = [], []
            for label in PERIODS:
                x = t[t.period == label]
                bb, tv = tstat(x[f].to_numpy(float), x[out].to_numpy(float), x.entry.to_numpy())
                cells.append(f'{bb:+.3f} ({tv:+.1f})'); ts.append(tv)
            ok = abs(ts[0]) >= 2.5 and abs(ts[1]) >= 2 and np.sign(ts[0]) == np.sign(ts[1])
            print(f'{f:<10}{"수익" if out == "ret" else "손절":<8}{cells[0]:<18}{cells[1]:<18}{"← 관계 있음" if ok else ""}')

    print('\n이어짐 비율 3분위별 거래 수익 평균 / 손절 비율 (탐색 3분위 경계를 검증에도)')
    cut = t[t.period == '탐색'].hist_up.quantile([1 / 3, 2 / 3]).to_numpy()
    t['grp'] = pd.cut(t.hist_up, [-np.inf, *cut, np.inf], labels=['낮음', '중간', '높음'])
    print(t.groupby(['grp', 'period'], observed=True).agg(건수=('ret', 'size'), 수익=('ret', 'mean'), 손절=('stop', 'mean'))
          .unstack().to_string(float_format=lambda v: f'{v:+.3f}'))

    m = t.groupby(['code', 'period']).ret.agg(['mean', 'size']).unstack()
    both = m[(m[('size', '탐색')] >= 2) & (m[('size', '검증')] >= 2)]
    rho = both[('mean', '탐색')].rank().corr(both[('mean', '검증')].rank())
    n = len(both)
    print(f'\n두 구간 모두 2건 이상 거래된 종목 {n}개: 종목별 평균 수익의 두 구간 순위 상관 {rho:+.3f} (t ≈ {rho * np.sqrt(n - 2) / np.sqrt(1 - rho ** 2):+.1f})')


if __name__ == '__main__':
    main()
