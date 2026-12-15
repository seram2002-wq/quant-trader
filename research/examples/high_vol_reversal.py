"""시장이 불안할 때 빠진 대형주는 되돌아오나 (일봉) — 2026-12-15

    python -m research.examples.high_vol_reversal

왜: 시장 변동성이 높을 때 단기 반전 수익이 커진다는 연구 (Nagel 2012: 유동성 공급자가 줄어 가격이 과하게 밀림).
    21절은 '그날 시장이 빠졌나'만 봤고, 변동성 수준으로 나눈 적은 없음.
자료: marcap 일봉 2011-01 ~ 2024-12 (봉인 전 구간만). VKOSPI 대신 시가총액 가중 KOSPI의 실현 변동성

규칙 (실행 전 확정, 결과를 보고 바꾸지 않음)
    종목·신호 : 28절과 같음. 직전 20거래일 평균 거래대금 상위 100 보통주, 그날 등락률 -3% 이하 ~ -15% 초과
    불안      : 그날까지 KOSPI 20거래일 일간 수익률 표준편차가 직전 750거래일(최소 120일) 중 상위 20% 이상
                (그날 종가에 사므로 그날까지 자료만 씀)
    주 규칙   : 불안한 날의 신호만, 그날 종가 매수 → 5거래일 뒤 종가 매도
    비용      : 왕복 약 0.33%
    참고만    : 보유 1·2·3·10일, 불안하지 않은 날, 상위 100 평균을 뺀 초과 수익
판정 (실행 전 확정): 주 규칙이 ① 거래당 비용 뒤 평균 > 0 ② 2011~2015, 2016~2020, 2021~2024 중 신호가 30건 이상인 구간 모두 > 0
    ③ 300건 이상 → '근거 있음', 아니면 '근거 없음'
결과: data/research/high_vol_reversal.csv
"""
import pandas as pd

from research.data import RESEARCH, load_panel
from research.examples.low_volume_reversal import DROP, END, MAX_DROP, PERIODS, START, TOP, net

HOLD, Q = 5, 0.8


def main():
    p = load_panel('2010-01-01', END)
    adv_amt = p.amount.shift(1).rolling(20, min_periods=15).mean()
    top = adv_amt.where(p.eligible).rank(axis=1, ascending=False) <= TOP
    vol = p.kospi.pct_change().rolling(20).std()
    calm_line = vol.rolling(750, min_periods=120).quantile(Q)
    fwd = {h: p.idx.shift(-h) / p.idx - 1 for h in (1, 2, 3, 5, 10)}
    univ = {h: fwd[h].where(top).mean(axis=1) for h in fwd}
    sig = (top & (p.ret <= -DROP) & (p.ret > -MAX_DROP)).loc[START:END]
    idx = sig.stack()
    idx = idx[idx].index
    pick = lambda w: w.loc[START:END].stack().reindex(idx).values
    t = pd.DataFrame({'day': idx.get_level_values(0), 'code': idx.get_level_values(1)})
    t['name'], t['ret'] = t['code'].map(p.names), pick(p.ret)
    t['vol'], t['line'] = vol.reindex(t['day']).values, calm_line.reindex(t['day']).values
    t['hot'] = t['vol'] >= t['line']
    for h in fwd:
        t[f'r{h}'], t[f'u{h}'] = pick(fwd[h]), univ[h].reindex(t['day']).values
    t = t.dropna(subset=['line'])
    t.to_csv(RESEARCH / 'high_vol_reversal.csv', index=False, encoding='utf-8')
    judge(t)


def judge(t):
    t = t.copy()
    t['day'] = pd.to_datetime(t['day'])
    hot, calm = t[t['hot']], t[~t['hot']]
    print(f'신호 {len(t)}건, 불안한 날 {hot["day"].nunique()}일 {len(hot)}건 / 아닌 날 {len(calm)}건')
    print('보유   쪽      거래   비용 전   비용 뒤   승률   상위100 뺀 초과')
    for h in (1, 2, 3, 5, 10):
        for label, s in [('불안', hot), ('평소', calm)]:
            s = s.dropna(subset=[f'r{h}'])
            n = net(s[f'r{h}'])
            print(f'{h:>3}일  {label}  {len(s):>7}{s[f"r{h}"].mean():>+9.2%}{n.mean():>+9.2%}{(n > 0).mean():>7.0%}'
                  f'{(s[f"r{h}"] - s[f"u{h}"]).mean():>+12.2%}')
    s = hot.dropna(subset=[f'r{HOLD}'])
    n = net(s[f'r{HOLD}'])
    parts = []
    print(f'\n주 규칙 (불안, {HOLD}일) 구간별:')
    for label, a, b in PERIODS:
        x = n[(s['day'] >= a) & (s['day'] <= f'{b}-12-31')]
        if len(x) >= 30:
            parts.append(x.mean())
        print(f'  {label}: {len(x)}건, 비용 뒤 {x.mean():+.2%}')
    ok = n.mean() > 0 and all(v > 0 for v in parts) and len(n) >= 300
    print(f'\n판정: {"근거 있음" if ok else "근거 없음"} (거래당 비용 뒤 {n.mean():+.2%}, {len(n)}건)')


if __name__ == '__main__':
    main()
