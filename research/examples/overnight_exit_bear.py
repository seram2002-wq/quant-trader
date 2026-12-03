"""밤사이 보유 v2 아침 매도 규칙이 하락장에서도 v0(시가 매도)보다 나은가 — 2026-12-02

    python -m research.examples.overnight_exit_bear

1분봉은 2025-12 이후만 있어(docs 23절) 하락장이 거의 없다. 야후 1시간봉(2023-11 ~)으로 넓혀 본다.
1시간봉 09시 봉 = 09:00 ~ 09:59, 10시 봉 = 10:00 ~ 10:59 (2026-11 1분봉 합과 일치 확인).
규칙 (전날 밤 SOXX < 0인 날만 v0와 다름):
    v0 = 시가 매도
    v2 = 09:00 ~ 10:59 고가가 시가 +1% 이상이면 시가 × 1.01, 아니면 10시 봉 종가(≈ 11:00)
    SOXX ≥ 0인 날 v2의 09:02 매도는 1시간봉으로 못 봐서 0으로 둔다 (1분봉 재현은 +0.12%p)
차이 = v2 ÷ 시가 - 1 (같은 날 같은 매수가라 기준가는 지워진다, 비용 같음)
국면: 전날 종가가 120일 평균 아래 = 하락장 (exit_timing과 같은 정의)
봉인: 2025-01 이후는 봉인 구간. 이 주제(아침 매도 시각)는 11-27 사용자 승인으로 사용, 따로 표시.
1분봉이 있는 날은 1분봉으로 같은 규칙을 계산해 1시간봉 근사가 맞는지 본다.
"""
import numpy as np
import pandas as pd
import yfinance as yf

from research.data import RESEARCH
from research.examples.overnight_exit_timing import morning

UP = 1.01


def rule(o, high, last):
    """(v2 매도가 ÷ 시가 - 1) %"""
    return (UP - 1) * 100 if high >= o * UP else (last / o - 1) * 100


def self_check():
    assert abs(rule(100, 101.5, 99) - 1) < 1e-9
    assert abs(rule(100, 100.9, 99) + 1) < 1e-9


def main():
    self_check()
    h = pd.read_csv(RESEARCH / 'intraday' / '069500_60m.csv', index_col=0)
    h.index = pd.to_datetime(h.index.str[:19])
    h['day'], h['hr'] = h.index.strftime('%Y%m%d'), h.index.hour
    d = pd.read_csv(RESEARCH / 'intraday' / '069500_1d.csv', index_col=0, parse_dates=True)
    d = d[(d['Open'] > 0) & (d['Volume'] > 0)]
    ma = d['Adj Close'].rolling(120).mean()
    bear = (d['Adj Close'] < ma).shift(1)                        # 전날 종가 기준
    us = yf.download('SOXX', start='2023-10-01', end='2026-11-28', auto_adjust=True, progress=False)['Close']
    soxx = us.squeeze().pct_change(fill_method=None) * 100
    soxx.index = soxx.index + pd.Timedelta(days=1)               # 미국 d 밤 → 한국 d+1 아침
    rows = []
    for day, g in h.groupby('day'):
        a, b = g[g.hr == 9], g[g.hr == 10]
        if len(a) != 1 or len(b) != 1 or a['Volume'].iloc[0] == 0:   # 2023 ~ 24 일부 09시 봉은 거래량 0 (시가 의심) → 뺌
            continue
        t = pd.Timestamp(day)
        s = soxx[soxx.index <= t]
        if not len(s) or (t - s.index[-1]).days > 4 or t not in bear.index or pd.isna(bear.loc[t]):
            continue
        o = a['Open'].iloc[0]
        row = {'day': day, 'soxx': s.iloc[-1], 'bear': bool(bear.loc[t]),
               'diff': rule(o, max(a['High'].iloc[0], b['High'].iloc[0]), b['Close'].iloc[0])}
        m = morning(day)
        if m is not None and len(m):
            row['diff_1m'] = rule(m['open'].iloc[0], m['high'].max(), m['close'].iloc[-1])
        rows.append(row)
    t = pd.DataFrame(rows)
    t.to_csv(RESEARCH / 'overnight_exit_bear.csv', index=False, encoding='utf-8')
    down = t[t.soxx < 0].copy()
    both = down.dropna(subset=['diff_1m'])
    print(f'{len(t)}일 ({t.day.min()} ~ {t.day.max()}), SOXX<0 {len(down)}일, 09시 봉 거래량 0으로 뺀 날 제외')
    print(f'근사 확인 (1분봉도 있는 {len(both)}일): 1시간봉 평균 {both["diff"].mean():+.3f}%p, 1분봉 {both["diff_1m"].mean():+.3f}%p, '
          f'같은 결과인 날 {np.mean(np.isclose(both["diff"], both["diff_1m"], atol=0.05)):.0%}')
    down['period'] = np.where(down.day < '20250101', '2023-11~2024 (열린 구간)', '2025~ (봉인, 승인)')

    def stat(g):
        x = g['diff']
        return pd.Series({'일수': len(x), 'v2-v0 평균 %p': round(x.mean(), 3), 'v2가 나은 날': f'{(x > 0).mean():.0%}',
                          '+1% 도달': f'{(x >= 0.999).mean():.0%}', '11:00 손실 평균': round(x[x < 0.999].mean(), 2),
                          't': round(x.mean() / x.std(ddof=1) * np.sqrt(len(x)), 1) if len(x) > 2 else np.nan})
    pd.set_option('display.width', 200)
    print(down.groupby(['period', 'bear']).apply(stat).rename(index={True: '하락장', False: '상승장'}).to_string())
    print(down.groupby('bear').apply(stat).rename(index={True: '하락장 전체', False: '상승장 전체'}).to_string())


if __name__ == '__main__':
    main()
