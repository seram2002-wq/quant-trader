"""노트북용: 급등주 재현 거래 표 + 일별 지수 (한 번 만들고 data/research/notebook/에 저장해 재사용) — 2026-12-16

    from research.notebooks.surge_data import trades, market
    t = trades()          # 거래 한 줄씩 (처음 몇 분, 이후 1초)
    m = market()          # 날짜별 코스피 지수 (전 종목 시총 가중, 직접 계산)

거래 표 열
    period  탐색(2016 ~ 2019) / 검증(2020 ~ 2024)      entry, exit  매수일, 매도일
    code    종목코드      trigger  첫 트리거 이름     why  매도 이유      held  보유 거래일
    ret     비용 뺀 거래 수익     stop  손절이면 1
    mcap    매수일 시가총액(원)   size  시총 3분위(소형·중형·대형, 기간마다)
    for_prev, for_5d, for_day, for_next   외국인 순매수 ÷ 거래대금: 매수 전날, 전 5일 합, 매수일, 다음 날
    ins_prev, ins_5d, ins_day, ins_next   기관합계 같은 것
    chg 매수일 등락, gap 갭, lvr 거래량 전일비(로그), r20·r60 20·60일 수익률, ext 20일선 이격 ÷ ADR,
    pbr, ey(1/PER), kvol 코스피 20일 변동성, disp 업종 쏠림(26절), regime 국면 (매수일 종가까지 자료)
2025년 이후는 봉인 구간이라 넣지 않는다.
"""
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / 'data' / 'research' / 'notebook'
PERIODS = {'탐색': ('2016-01-01', '2019-12-31'), '검증': ('2020-01-01', '2024-12-31')}


def _build():
    from research.data import load_panel
    from research.examples.surge_foreign import flow_matrix, ratio
    from research.examples.surge_factors import KR
    from research.examples.surge_leader_dispersion import dispersion
    from research.examples.surge_prism import TRIGGERS, build, simulate
    p = load_panel('2015-06-01', PERIODS['검증'][1])
    d = build(p)
    V = d['V']
    flows = {k: flow_matrix(p.dates, p.codes, who) for k, who in (('for', '외국인'), ('ins', '기관합계'))}
    mcap = p.mcap.to_numpy()
    C, O = d['C'], d['O']
    with np.errstate(divide='ignore', invalid='ignore'):
        per = p.krx['per'].reindex(index=p.dates, columns=p.codes).to_numpy(float)
        val = {'chg': p.ret.to_numpy(), 'gap': O / np.roll(C, 1, 0) - 1, 'lvr': np.log(np.clip(V / np.roll(V, 1, 0), 0.05, 50)),
               'r20': C / np.roll(C, 20, 0) - 1, 'r60': C / np.roll(C, 60, 0) - 1, 'ext': d['ext'],
               'pbr': p.krx['pbr'].reindex(index=p.dates, columns=p.codes).to_numpy(float), 'ey': np.where(per > 0, 1 / per, np.nan)}
    kvol = p.kospi.pct_change().rolling(20).std().to_numpy()
    disp = dispersion(p).reindex(p.dates).to_numpy()
    rows = []
    for label, (a, b) in PERIODS.items():
        days = np.where((p.dates >= pd.Timestamp(a)) & (p.dates <= pd.Timestamp(b)))[0]
        _, tr = simulate(days, d, 'D', 'P')
        for r, held, why, trig, e, c in tr:
            row = {'period': label, 'entry': p.dates[e], 'exit': p.dates[min(e + held, len(p.dates) - 1)],
                   'code': p.codes[c], 'trigger': TRIGGERS[trig] if 0 <= trig < len(TRIGGERS) else str(trig),
                   'why': why, 'held': held, 'ret': r, 'stop': int(why == '손절'), 'mcap': mcap[e, c],
                   **{k: v[e, c] for k, v in val.items()}, 'kvol': kvol[e], 'disp': disp[e], 'regime': KR[int(d['reg'][e])]}
            for k, F in flows.items():
                row[f'{k}_prev'] = ratio(F, V, e - 1, e - 1, c)
                row[f'{k}_5d'] = ratio(F, V, e - 5, e - 1, c)
                row[f'{k}_day'] = ratio(F, V, e, e, c)
                row[f'{k}_next'] = ratio(F, V, e + 1, e + 1, c) if held > 1 else np.nan
            rows.append(row)
    t = pd.DataFrame(rows).replace([np.inf, -np.inf], np.nan)
    t['size'] = t.groupby('period')['mcap'].transform(lambda s: pd.qcut(s, 3, labels=['소형', '중형', '대형'])).astype(str)
    m = pd.DataFrame({'date': p.dates, 'kospi': p.kospi.to_numpy()})
    return t, m[(m.date >= PERIODS['탐색'][0]) & (m.date <= PERIODS['검증'][1])]


def _load(name, rebuild):
    path = CACHE / f'{name}.parquet'
    if rebuild or not path.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        t, m = _build()
        t.to_parquet(CACHE / 'surge_trades.parquet', index=False)
        m.to_parquet(CACHE / 'market.parquet', index=False)
    return pd.read_parquet(path)


def trades(rebuild=False):
    return _load('surge_trades', rebuild)


def market(rebuild=False):
    return _load('market', rebuild)
