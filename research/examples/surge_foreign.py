"""급등주 거래와 일별 외국인 순매수 (48절) — 2026-12-15

    python -m research.examples.surge_foreign [투자자 (기본 외국인, 예: 기관합계)]

자료: 24절 일봉 재현(프리즘 혼합 × 프리즘대로) 거래, 2016 ~ 2019(탐색) · 2020 ~ 2024(검증).
      외국인 일별 순매수 = data/research/flow_daily (tools/fetch_daily_flow.py). 2015년 이전은 안 받아서 탐색이 2016년부터
실행 전 확정:
    특징 (모두 외국인 순매수 거래대금 ÷ 그날 전체 거래대금)
        전날     : 매수 전날 (15:00 매수 때 알 수 있음)
        5일      : 매수 전 5거래일 합 ÷ 거래대금 합 (알 수 있음)
        매수일   : 매수한 날 (장 마감 뒤 확정이라 15:00엔 모름 → 다음 날 매도 판단용)
        다음날   : 매수 다음 날 (이 날 종가부터 끝까지의 남은 수익과 비교, 하루 넘게 보유한 거래만)
    결과: 거래 수익 (다음날 특징은 남은 수익), 손절 여부
    검정: 순위 상관, 매수일로 묶은 t (40절과 같음). 인정 = 탐색 |t| ≥ 2.5, 검증 같은 부호 |t| ≥ 2
    덧붙여 '외국인 대량 순매도'(특징 ≤ −10%) 거래의 평균 수익을 나머지와 비교 (참고용, 판정은 위 검정으로)
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from research.data import load_panel
from research.evaluate import VALID
from research.examples.surge_prism import build, simulate
from research.examples.surge_trigger_assoc import tstat

FLOW = Path(__file__).resolve().parents[2] / 'data' / 'research' / 'flow_daily'
PERIODS = {'탐색': ('2016-01-01', '2019-12-31'), '검증': VALID}
BIG_SELL = -0.10


def flow_matrix(dates, codes, who='외국인'):
    """[날, 종목] 외국인 순매수 거래대금 (자료 없는 날은 nan)"""
    f = pd.concat([pd.read_parquet(p, columns=['date', 'ticker', '순매수거래대금']) for p in sorted(FLOW.glob(f'*_{who}.parquet'))])
    m = f.pivot_table(index='date', columns='ticker', values='순매수거래대금', aggfunc='sum')
    m.index = pd.to_datetime(m.index)
    return m.reindex(index=pd.to_datetime(dates), columns=codes).to_numpy(float)


def ratio(F, V, t0, t1, c):
    """[t0, t1] 날들의 외국인 순매수 합 ÷ 거래대금 합"""
    f, v = F[t0:t1 + 1, c], V[t0:t1 + 1, c]
    return np.nan if np.isnan(f).any() or not np.nansum(v) > 0 else f.sum() / np.nansum(v)


def self_check():
    F = np.array([[10.], [-30], [np.nan]])
    V = np.array([[100.], [100], [100]])
    assert ratio(F, V, 0, 0, 0) == 0.1 and ratio(F, V, 0, 1, 0) == -0.1 and np.isnan(ratio(F, V, 1, 2, 0))


def main():
    self_check()
    p = load_panel('2015-06-01', VALID[1])
    d = build(p)
    C, V = d['C'], d['V']
    who = sys.argv[1] if len(sys.argv) > 1 else '외국인'
    F = flow_matrix(p.dates, p.codes, who)
    print(f'{who} 자료가 있는 칸 {np.isfinite(F).mean():.0%}')
    feats = ('전날', '5일', '매수일', '다음날')
    res = {}
    for label, (a, b) in PERIODS.items():
        days = np.where((p.dates >= pd.Timestamp(a)) & (p.dates <= pd.Timestamp(b)))[0]
        _, trades = simulate(days, d, 'D', 'P')
        rows = []
        for r, held, why, _, e, c in trades:
            row = {'r': r, 'stop': float(why == '손절'), 'day': e,
                   '전날': ratio(F, V, e - 1, e - 1, c), '5일': ratio(F, V, e - 5, e - 1, c), '매수일': ratio(F, V, e, e, c),
                   '다음날': np.nan, 'rest': np.nan}
            if held > 1:
                row['다음날'] = ratio(F, V, e + 1, e + 1, c)
                row['rest'] = (1 + r) * C[e, c] / C[e + 1, c] - 1        # 다음 날 종가부터 끝까지 (비용은 근사)
            rows.append(row)
        res[label] = pd.DataFrame(rows)
        print(f'{label}: 거래 {len(rows)}건, 평균 {res[label].r.mean():+.2%}')
    print(f'\n{"특징":<8}{"결과":<10}{"탐색 상관 (t)":<18}{"검증 상관 (t)":<18}')
    for f in feats:
        for out, name in ((('rest', '남은 수익') if f == '다음날' else ('r', '거래 수익')), ('stop', '손절')):
            cells, ts = [], []
            for label in PERIODS:
                t = res[label]
                bb, tv = tstat(t[f].to_numpy(float), t[out].to_numpy(float), t['day'].to_numpy())
                cells.append(f'{bb:+.3f} ({tv:+.1f})'); ts.append(tv)
            ok = abs(ts[0]) >= 2.5 and abs(ts[1]) >= 2 and np.sign(ts[0]) == np.sign(ts[1])
            print(f'{f:<8}{name:<10}{cells[0]:<18}{cells[1]:<18}{"← 관계 있음" if ok else ""}')
    print(f'\n참고: {who} 대량 순매도(≤ {BIG_SELL:.0%}) 거래 vs 나머지 — 평균 수익 (건수)')
    for f in feats:
        out = 'rest' if f == '다음날' else 'r'
        cells = []
        for label in PERIODS:
            t = res[label].dropna(subset=[f, out])
            s, o = t[t[f] <= BIG_SELL][out], t[t[f] > BIG_SELL][out]
            cells.append(f'{s.mean():+.2%} ({len(s)}) / {o.mean():+.2%} ({len(o)})')
        print(f'   {f:<6} 탐색 {cells[0]:<32} 검증 {cells[1]}')


if __name__ == '__main__':
    main()
