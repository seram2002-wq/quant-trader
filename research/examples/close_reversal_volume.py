"""장 마감 반전: 거래량 적게 빠진 종목만 사면 되돌아오나 — 2026-12-15

    python -m research.examples.close_reversal_volume     (API 안 부름. 21절이 받아 둔 data/minute_hist만 씀)

왜: 거래량 없이 빠지면 일시적 유동성 충격이라 되돌아오고, 거래량 많이 빠지면 정보(악재)라 이어진다는 연구 결과
    (Campbell·Grossman·Wang 1993 계열). v1은 둘을 구분하지 않고 많이 빠진 순으로 삼.
봉인 해제: 21절과 같은 2025-12-01 ~ 2026-11-20 분봉 (사용자 승인 12-14 "Yes, check it"). 손대지 않은 검증 구간 없음.

후보 (21절 재현과 같음): 그날 거래대금 상위 보통주 11개 중 14:29 종가가 시가 대비 -2% 이하 ~ -15% 초과, 15:14 종가에 매도
거래량 비율 vr = 13:16 ~ 14:29 거래량 ÷ 직전 20거래일 하루 평균 거래량 (그날 이후 자료는 안 씀)
규칙 (실행 전 확정, 결과를 보고 바꾸지 않음)
    낮은 거래량 : 그날 후보 중 vr이 전체 기간 후보 vr 중앙값 이하인 것만, 많이 빠진 순 최대 4개
    비교        : v1 재현 (vr 상관없이 많이 빠진 순 4개), 높은 거래량 (중앙값 초과만)
    비용        : 가상 장부와 같게 (tools/v3_report.trade, 종목당 240만 원, 거래세 포함 왕복 약 0.33%)
    shortcut: 중앙값을 전체 기간으로 잡아 조금 미리 아는 셈. 근거가 나오면 지난 기간만으로 다시 잼
판정 (실행 전 확정): 낮은 거래량이 ① 거래당 평균 손익 > 0 ② 앞·뒤 반기 모두 > 0 ③ 100건 이상 → '근거 있음', 아니면 '근거 없음'
    참고: 낮은 거래량 - v1 재현 차이가 반기 모두 플러스인지
"""
import numpy as np
import pandas as pd

from research.data import RESEARCH
from research.examples.close_reversal_market_filter import (DROP, HIST, MAX_DROP, NAME_EXCLUDE, SLOTS, START, TOP,
                                                            close_before)
from tools.v3_report import BUDGET, trade
from trader import marcap

END = '2026-11-20'


def candidates():
    cols = ['Date', 'Code', 'Name', 'Dept', 'Market', 'Open', 'Low', 'Volume', 'Amount']
    df = pd.concat([pd.read_parquet(marcap.path_of(y), columns=cols) for y in (2025, 2026)])
    df = df[df['Market'].isin(marcap.MARKETS) & df['Code'].str.endswith('0')].sort_values('Date')
    df['adv20'] = df.groupby('Code')['Volume'].transform(lambda v: v.shift(1).rolling(20).mean())
    df = df[(df['Date'] >= START) & (df['Date'] <= END)]
    df = df[~df['Name'].fillna('').str.contains(NAME_EXCLUDE) & ~df['Dept'].fillna('').str.contains('관리|SPAC|환기')]
    rows = []
    for date, g in df.groupby('Date'):
        day = pd.Timestamp(date).strftime('%Y%m%d')
        for r in g.nlargest(TOP, 'Amount').itertuples():
            path = HIST / day / f'{r.Code}_151500.csv'
            if r.Low > r.Open * (1 - DROP) or not path.exists():
                continue
            b = pd.read_csv(path, dtype={'time': str})
            entry, exit_ = close_before(b, '143000'), close_before(b, '151500')
            drop = entry / r.Open - 1
            if not (-MAX_DROP < drop <= -DROP) or not r.adv20 > 0:
                continue
            vr = b.loc[b['time'] < '143000', 'volume'].sum() / r.adv20
            rows.append({'day': day, 'code': r.Code, 'name': r.Name, 'drop': drop, 'vr': vr, 'entry': entry, 'exit': exit_,
                         'pnl': trade(entry, exit_)})
    return pd.DataFrame(rows).dropna(subset=['pnl'])


def top4(c):
    return c.sort_values('drop').groupby('day').head(SLOTS)


def main():
    c = candidates()
    c.to_csv(RESEARCH / 'close_reversal_volume.csv', index=False, encoding='utf-8')
    med = c['vr'].median()
    mid = sorted(c['day'].unique())[c['day'].nunique() // 2]
    print(f'후보 {len(c)}개, {c["day"].nunique()}일, vr 중앙값 {med:.3f}, 반기 경계 {mid}')
    base = top4(c)
    print('규칙         거래  거래당(원)  비용 전   승률  앞 반기(원)  뒤 반기(원)  v1 대비 앞/뒤')
    out = {}
    for label, s in [('v1 재현', base), ('낮은 거래량', top4(c[c['vr'] <= med])), ('높은 거래량', top4(c[c['vr'] > med]))]:
        h = [s[s['day'] < mid]['pnl'].mean(), s[s['day'] >= mid]['pnl'].mean()]
        d = [h[0] - base[base['day'] < mid]['pnl'].mean(), h[1] - base[base['day'] >= mid]['pnl'].mean()]
        out[label] = (s, h)
        print(f'{label:<10}{len(s):>6}{s["pnl"].mean():>11,.0f}{(s["exit"] / s["entry"] - 1).mean():>+9.2%}'
              f'{(s["pnl"] > 0).mean():>7.0%}{h[0]:>12,.0f}{h[1]:>12,.0f}{d[0]:>+10,.0f} / {d[1]:+,.0f}')
    q = pd.qcut(c['vr'], 4, labels=['1 적음', '2', '3', '4 많음'])
    print('\n후보 전체 vr 4분위 (비용 전 평균, 거래당 원):')
    print(c.groupby(q, observed=True).agg(n=('pnl', 'size'), gross=('exit', lambda x: (x / c.loc[x.index, 'entry'] - 1).mean()),
                                         pnl=('pnl', 'mean')).round(4).to_string())
    s, h = out['낮은 거래량']
    ok = s['pnl'].mean() > 0 and all(x > 0 for x in h) and len(s) >= 100
    print(f'\n판정: {"근거 있음" if ok else "근거 없음"} (거래당 {s["pnl"].mean():+,.0f}원 = {s["pnl"].mean() / BUDGET:+.2%}, '
          f'반기 {h[0]:+,.0f} / {h[1]:+,.0f}, {len(s)}건)')


if __name__ == '__main__':
    main()
