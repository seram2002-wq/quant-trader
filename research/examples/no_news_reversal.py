"""공시 없이 빠진 대형주는 되돌아오나 (일봉) — 2026-12-15

    python -m research.examples.no_news_reversal

왜: 뉴스 있는 하락은 이어지고 뉴스 없는 하락은 되돌아온다는 연구 (Chan 2003). v2는 악재 공시 몇 종류만 걸렀고
    4주 동안 한 번도 안 걸림. 여기서는 공시가 하나라도 있었나로 넓게 나눔.
자료: marcap 일봉, DART 주요사항보고서(B)·거래소공시(I) (tools/backfill_dart.py), 2011-01 ~ 2024-12 (봉인 전 구간만)

규칙 (실행 전 확정, 결과를 보고 바꾸지 않음)
    종목·신호 : 28절과 같음. 직전 20거래일 평균 거래대금 상위 100 보통주, 그날 등락률 -3% 이하 ~ -15% 초과
    공시 있음 : 그 종목의 B·I 공시 접수일이 전 거래일 또는 그날 (전날 장 마감 뒤 공시가 그날 주가에 반영되므로)
    주 규칙   : 공시 없음만, 그날 종가 매수 → 5거래일 뒤 종가 매도
    비용      : 왕복 약 0.33% (체결 차이 0.05% × 2, 수수료 0.015% × 2, 매도 세금 0.2%)
    참고만    : 보유 1·2·3·10일, 공시 있음 쪽, 상위 100 평균을 뺀 초과 수익
    shortcut: 언론 뉴스는 자료가 없어 공시만 봄 (뉴스만 있는 하락은 '공시 없음'에 섞임)
판정 (실행 전 확정): 주 규칙이 ① 거래당 비용 뒤 평균 > 0 ② 2011~2015, 2016~2020, 2021~2024 모두 > 0 ③ 300건 이상
    → '근거 있음', 아니면 '근거 없음'
결과: data/research/no_news_reversal.csv
"""
import pandas as pd

from research.data import RESEARCH, load_panel
from research.examples.low_volume_reversal import DROP, END, MAX_DROP, PERIODS, START, TOP, net
from tools.collect_dart import OUT_DIR

HOLD = 5


def filings():
    """(접수일, 종목) 집합, 2010-12 ~ 2024-12"""
    keys = set()
    for p in sorted(OUT_DIR.glob('20*.csv')):
        if not '20101201' <= p.stem <= '20241231':
            continue
        d = pd.read_csv(p, dtype=str, usecols=['rcept_dt', 'stock_code']).dropna()
        keys.update(zip(pd.to_datetime(d['rcept_dt']), d['stock_code'].str.strip()))
    return keys


def main():
    p = load_panel('2010-11-01', END)
    adv_amt = p.amount.shift(1).rolling(20, min_periods=15).mean()
    top = adv_amt.where(p.eligible).rank(axis=1, ascending=False) <= TOP
    fwd = {h: p.idx.shift(-h) / p.idx - 1 for h in (1, 2, 3, 5, 10)}
    univ = {h: fwd[h].where(top).mean(axis=1) for h in fwd}
    sig = (top & (p.ret <= -DROP) & (p.ret > -MAX_DROP)).loc[START:END]
    idx = sig.stack()
    idx = idx[idx].index
    pick = lambda w: w.loc[START:END].stack().reindex(idx).values
    t = pd.DataFrame({'day': idx.get_level_values(0), 'code': idx.get_level_values(1)})
    t['name'], t['ret'] = t['code'].map(p.names), pick(p.ret)
    for h in fwd:
        t[f'r{h}'], t[f'u{h}'] = pick(fwd[h]), univ[h].reindex(t['day']).values
    prev = dict(zip(p.dates[1:], p.dates[:-1]))
    f = filings()
    days_with = {d for d, _ in f}
    t = t[t['day'].isin(days_with)]                    # DART 파일이 없는 날은 판단 못 함 → 뺌
    t['news'] = [(d, c) in f or (prev.get(d), c) in f for d, c in zip(t['day'], t['code'])]
    t.to_csv(RESEARCH / 'no_news_reversal.csv', index=False, encoding='utf-8')
    judge(t)


def judge(t):
    t = t.copy()
    t['day'] = pd.to_datetime(t['day'])
    quiet, loud = t[~t['news']], t[t['news']]
    print(f'신호 {len(t)}건 (DART 있는 날만), 공시 없음 {len(quiet)} / 있음 {len(loud)}')
    print('보유   쪽      거래   비용 전   비용 뒤   승률   상위100 뺀 초과')
    for h in (1, 2, 3, 5, 10):
        for label, s in [('없음', quiet), ('있음', loud)]:
            s = s.dropna(subset=[f'r{h}'])
            n = net(s[f'r{h}'])
            print(f'{h:>3}일  {label}  {len(s):>7}{s[f"r{h}"].mean():>+9.2%}{n.mean():>+9.2%}{(n > 0).mean():>7.0%}'
                  f'{(s[f"r{h}"] - s[f"u{h}"]).mean():>+12.2%}')
    s = quiet.dropna(subset=[f'r{HOLD}'])
    n = net(s[f'r{HOLD}'])
    parts = []
    print(f'\n주 규칙 (공시 없음, {HOLD}일) 구간별:')
    for label, a, b in PERIODS:
        x = n[(s['day'] >= a) & (s['day'] <= f'{b}-12-31')]
        parts.append(x.mean())
        print(f'  {label}: {len(x)}건, 비용 뒤 {x.mean():+.2%}')
    ok = n.mean() > 0 and all(v > 0 for v in parts) and len(n) >= 300
    print(f'\n판정: {"근거 있음" if ok else "근거 없음"} (거래당 비용 뒤 {n.mean():+.2%}, {len(n)}건)')


if __name__ == '__main__':
    main()
