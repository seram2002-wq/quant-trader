"""거래량 적게 빠진 대형주를 종가에 사서 며칠 들고 가면 되돌아오나 (일봉) — 2026-12-15

    python -m research.examples.low_volume_reversal

왜: 27절에서 거래량 적게 빠진 종목이 45분 안에 비용 전 +0.11% 되돌아왔지만 비용(약 0.33%)을 못 넘음.
    며칠 들고 가면 되돌아오는 폭이 커져 비용을 한 번만 내고 넘을 수 있는지 (Conrad·Hameed·Niden 1994: 거래량 적은 하락은 반전).
    9절의 단기 반전 1주는 거래량 조건이 없었음.
자료: marcap 일봉 2011-01 ~ 2024-12 (봉인 전 구간만)

규칙 (실행 전 확정, 결과를 보고 바꾸지 않음)
    종목   : 그날 기준 직전 20거래일 평균 거래대금 상위 100 보통주 (관리·스팩·환기 제외)
    신호   : 그날 등락률 -3% 이하 ~ -15% 초과, 거래량 비율 vr = 그날 거래량 ÷ 직전 20거래일 평균 거래량 ≤ 1.0
    매매   : 그날 종가에 사서 5거래일 뒤 종가에 팜 (수익률은 등락률을 이어 붙여 액면분할에 안 흔들림)
    비용   : 가상 장부와 같게 체결 차이 0.05% × 2, 수수료 0.015% × 2, 매도 세금 0.2% (왕복 약 0.33%)
    참고만 : 보유 1·2·3·10일, vr > 1.0 (거래량 많이 빠짐), 같은 날 상위 100 평균을 뺀 초과 수익
    shortcut: 상장폐지 등으로 보유 기간을 못 채운 거래는 뺌 (약간 낙관적), 겹치는 거래를 따로 셈 (자금 배분 없음)
판정 (실행 전 확정): 주 규칙이 ① 거래당 비용 뒤 평균 > 0 ② 2011~2015, 2016~2020, 2021~2024 세 구간 모두 > 0
    ③ 300건 이상 → '근거 있음', 아니면 '근거 없음'
결과: data/research/low_volume_reversal.csv (신호가 난 종목·날짜 전부, 거래량 조건 상관없이)
"""
import numpy as np
import pandas as pd

from research.data import RESEARCH, load_panel

START, END, TOP, DROP, MAX_DROP, VR, HOLD = '2011-01-01', '2024-12-31', 100, 0.03, 0.15, 1.0, 5
SLIP, FEE, TAX = 0.0005, 0.00015, 0.002
PERIODS = [('2011~2015', '2011', '2015'), ('2016~2020', '2016', '2020'), ('2021~2024', '2021', '2024')]


def net(r):
    return (1 + r) * (1 - SLIP) * (1 - FEE - TAX) / ((1 + SLIP) * (1 + FEE)) - 1


assert abs(net(0) + 0.0033) < 0.0002                    # 같은 가격이면 왕복 약 -0.33%


def main():
    p = load_panel('2010-11-01', END)
    adv_amt = p.amount.shift(1).rolling(20, min_periods=15).mean()
    adv_vol = p.volume.shift(1).rolling(20, min_periods=15).mean()
    top = adv_amt.where(p.eligible).rank(axis=1, ascending=False) <= TOP
    fwd = {h: p.idx.shift(-h) / p.idx - 1 for h in (1, 2, 3, 5, 10)}
    univ_mean = {h: fwd[h].where(top).mean(axis=1) for h in fwd}
    sig = top & (p.ret <= -DROP) & (p.ret > -MAX_DROP)
    sig = sig.loc[START:END]
    idx = sig.stack()
    idx = idx[idx].index                                   # (날짜, 종목)
    pick = lambda w: w.loc[START:END].stack().reindex(idx).values
    t = pd.DataFrame({'day': idx.get_level_values(0), 'code': idx.get_level_values(1)})
    t['name'] = t['code'].map(p.names)
    t['ret'], t['vr'] = pick(p.ret), pick(p.volume / adv_vol)
    for h in fwd:
        t[f'r{h}'] = pick(fwd[h])
        t[f'u{h}'] = univ_mean[h].reindex(t['day']).values
    t.to_csv(RESEARCH / 'low_volume_reversal.csv', index=False, encoding='utf-8')
    judge(t)


def judge(t):
    t = t.copy()
    t['day'] = pd.to_datetime(t['day'])
    low, high = t[t['vr'] <= VR], t[t['vr'] > VR]
    print(f'신호 {len(t)}건 ({t["day"].dt.year.min()} ~ {t["day"].dt.year.max()}), 거래량 적음 {len(low)} / 많음 {len(high)}')
    print('보유   쪽      거래   비용 전   비용 뒤   승률   상위100 뺀 초과')
    for h in (1, 2, 3, 5, 10):
        for label, s in [('적음', low), ('많음', high)]:
            s = s.dropna(subset=[f'r{h}'])
            n = net(s[f'r{h}'])
            print(f'{h:>3}일  {label}  {len(s):>7}{s[f"r{h}"].mean():>+9.2%}{n.mean():>+9.2%}{(n > 0).mean():>7.0%}'
                  f'{(s[f"r{h}"] - s[f"u{h}"]).mean():>+12.2%}')
    s = low.dropna(subset=[f'r{HOLD}'])
    n = net(s[f'r{HOLD}'])
    parts = []
    print(f'\n주 규칙 (거래량 적음, {HOLD}일) 구간별:')
    for label, a, b in PERIODS:
        x = n[(s['day'] >= a) & (s['day'] <= f'{b}-12-31')]
        parts.append(x.mean())
        print(f'  {label}: {len(x)}건, 비용 뒤 {x.mean():+.2%}')
    ok = n.mean() > 0 and all(v > 0 for v in parts) and len(n) >= 300
    print(f'\n판정: {"근거 있음" if ok else "근거 없음"} (거래당 비용 뒤 {n.mean():+.2%}, {len(n)}건)')


if __name__ == '__main__':
    main()
