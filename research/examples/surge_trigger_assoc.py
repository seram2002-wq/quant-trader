"""급등주 트리거별로 손절과 관계있는 가치·공시·차트 특징 찾기 (40절) — 2026-12-15

    python -m research.examples.surge_trigger_assoc

자료: 24절 일봉 재현(프리즘 혼합 × 프리즘대로) 거래, 봉인 전 구간만. 거래마다 그날 걸린 트리거 전부(hits)
결과: 손절로 끝났나(손절 = 1), 거래 수익
특징 (매수일 종가까지 자료만)
    차트: 당일 등락, 갭, 거래량 전일비(로그), 시총(로그), 20·60일 수익률, 20일선 이격 ÷ ADR, 코스피 20일 변동성
    가치·수급: PBR, 이익수익률(1/PER), 외국인 3개월 순매수 ÷ 시총
    공시 (매수일 포함 직전 5거래일, 거래소·주요사항 공시):
        물량    : 유상증자·전환사채·신주인수권·교환사채·자기주식처분·담보·최대주주변경
        조회공시: 조회공시요구
        호재    : 자기주식취득·소각·공급계약
        실적    : 매출액또는손익구조·영업실적·잠정
기준 (실행 전 확정)
    트리거별(그 트리거가 걸린 거래, 탐색·검증 각 30건 이상)·특징별로 손절 여부와 순위 상관, 매수일로 묶은 t값
    '관계 있음': 탐색 |t| ≥ 2.5, 검증도 같은 부호 |t| ≥ 2 (검정 수가 많아 탐색을 엄격하게)
    공시 특징은 해당 거래가 탐색·검증 각 10건 이상일 때만
"""
import re
from pathlib import Path

import numpy as np
import pandas as pd

from research.data import load_panel
from research.evaluate import SEARCH, VALID
from research.examples.surge_factors import trades_with_features
from research.examples.surge_leader_dispersion import dispersion
from research.examples.surge_prism import TRIGGERS, build

FILINGS = {'물량': r'유상증자|전환사채|신주인수권|교환사채|자기주식처분|담보|최대주주변경',
           '조회공시': r'조회공시',
           '호재공시': r'자기주식취득|소각|공급계약',
           '실적공시': r'매출액또는손익구조|영업실적|잠정'}
CHART = ['chg', 'gap', 'lvr', 'lmcap', 'r20', 'r60', 'ext', 'kvol']
VALUE = ['pbr', 'ey', 'frg3']


def filing_flags(p, window=5):
    fs = sorted(Path('data/dart').glob('*.csv'))
    d = pd.concat([pd.read_csv(f, dtype={'stock_code': str, 'rcept_dt': str}, usecols=['rcept_dt', 'stock_code', 'report_nm'])
                   for f in fs if '2011' <= f.stem[:4] <= '2024'])
    d = d.dropna(subset=['stock_code'])
    d['day'] = pd.to_datetime(d['rcept_dt'])
    out = {}
    for k, pat in FILINGS.items():
        x = d[d['report_nm'].str.contains(pat, regex=True)]
        m = x.groupby(['day', 'stock_code']).size().unstack().reindex(columns=p.codes)
        m = m.reindex(m.index.union(p.dates)).fillna(0)
        m = m.rolling(f'{window * 7 // 5 + 1}D').sum()                 # 달력 기준 근사 (5거래일 ≈ 8일)
        out[k] = (m.reindex(p.dates) > 0).astype('float32')
    return out


def tstat(x, y, g):
    """순위 상관과 매수일로 묶은 t (순위를 표준화해 기울기 = 상관)"""
    ok = ~(np.isnan(x) | np.isnan(y))
    x, y, g = x[ok], y[ok], g[ok]
    if len(x) < 30 or np.std(x) == 0:
        return np.nan, np.nan
    rx = pd.Series(x).rank().to_numpy(); ry = pd.Series(y).rank().to_numpy()
    rx = (rx - rx.mean()) / rx.std(); ry = (ry - ry.mean()) / ry.std()
    b = (rx * ry).mean()
    e = ry - b * rx
    s = pd.DataFrame({'g': g, 'v': rx * e}).groupby('g')['v'].sum().to_numpy()
    se = np.sqrt((s ** 2).sum()) / len(rx)
    return b, b / se


def self_test():
    rng = np.random.default_rng(0)
    x = rng.normal(size=600); g = np.arange(600)
    b, t = tstat(x, x + rng.normal(size=600), g)
    assert b > 0.5 and t > 10, (b, t)
    b, t = tstat(x, rng.normal(size=600), g)
    assert abs(t) < 3.5, t


def main():
    self_test()
    p = load_panel('2011-01-01', VALID[1])
    d = build(p)
    kvol = p.kospi.pct_change().rolling(20).std()
    t = trades_with_features(p, d, dispersion(p), kvol)
    day, code = t['day'].to_numpy(), p.codes[t['code'].to_numpy()]
    key = list(zip(day, code))
    extra = {'pbr': p.krx['pbr'].where(p.krx['pbr'] > 0), 'ey': 1 / p.krx['per'].where(p.krx['per'] > 0),
             'frg3': p.krx['foreign3'] / p.mcap}
    extra.update(filing_flags(p))
    for k, w in extra.items():
        t[k] = w.stack(future_stack=True).reindex(key).to_numpy()
    hits = d['hits'][:, t['entry'].to_numpy(), t['code'].to_numpy()].T   # 거래 × 트리거
    t['stop'] = t['why'].str.startswith('손절').astype(float)
    g = pd.to_datetime(t['day']).astype('int64').to_numpy()
    print(f"거래 탐색 {(t.period == '탐색').sum()}건, 검증 {(t.period == '검증').sum()}건, 손절 비율 {t['stop'].mean():.0%}")
    rows = []
    for i, trig in enumerate(TRIGGERS):
        m = hits[:, i]
        s, v = m & (t.period == '탐색').to_numpy(), m & (t.period == '검증').to_numpy()
        if s.sum() < 30 or v.sum() < 30:
            print(f'  {trig}: 거래 부족 ({s.sum()} / {v.sum()})'); continue
        print(f"\n[{trig}] 탐색 {s.sum()}건 손절 {t['stop'][s].mean():.0%} 거래당 {t['ret'][s].mean():+.2%} / "
              f"검증 {v.sum()}건 손절 {t['stop'][v].mean():.0%} 거래당 {t['ret'][v].mean():+.2%}")
        for f in CHART + VALUE + list(FILINGS):
            if f in FILINGS and (t[f][s].sum() < 10 or t[f][v].sum() < 10):
                continue
            (b1, t1), (b2, t2) = (tstat(t[f].to_numpy()[mm], t['stop'].to_numpy()[mm], g[mm]) for mm in (s, v))
            ok = abs(t1) >= 2.5 and abs(t2) >= 2 and np.sign(t1) == np.sign(t2)
            extra_txt = ''
            if f in FILINGS:
                a1, a2 = t['stop'][s & (t[f] > 0).to_numpy()].mean(), t['stop'][s & (t[f] == 0).to_numpy()].mean()
                extra_txt = f'  (탐색 공시 있음 손절 {a1:.0%} vs 없음 {a2:.0%}, {int(t[f][s].sum())}건)'
            rows.append({'trigger': trig, 'feat': f, 'r_s': b1, 't_s': t1, 'r_v': b2, 't_v': t2, 'ok': ok})
            if ok or abs(t1) >= 2.5:
                print(f"  {f:<8} 탐색 {b1:+.3f} (t {t1:+.1f}) / 검증 {b2:+.3f} (t {t2:+.1f}) {'← 관계 있음' if ok else ''}{extra_txt}")
    r = pd.DataFrame(rows)
    Path('data/research').mkdir(exist_ok=True)
    r.to_csv('data/research/surge_trigger_assoc.csv', index=False, encoding='utf-8-sig')
    print(f"\n검정 {len(r)}개 중 '관계 있음' {int(r['ok'].sum())}개")
    print(r[r['ok']].round(3).to_string(index=False))


if __name__ == '__main__':
    main()
