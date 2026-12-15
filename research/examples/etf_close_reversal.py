"""장 마감 반전을 업종·지수 ETF로 — 2026-12-14

    python -m research.examples.etf_close_reversal            (장 마감 뒤에. 한국투자 API를 부름, 받은 분봉은 캐시)
    python -m research.examples.etf_close_reversal --judge    (받은 결과로 표만 다시)

왜: 주식 장 마감 반전은 비용 전에도 0 근처, 매도 거래세 0.2%가 붙어 비용 뒤 마이너스 (docs 21절, 12-14 실전 후보 분석).
    ETF는 거래세가 없어 왕복 비용이 수수료 + 체결 차이뿐.
봉인 해제: 한국투자 API가 지난 1분봉을 약 1년치만 줘서(12-14 기준 2025-12-15부터) 2025년 이후 봉인 구간을 쓴다 (사용자 승인 12-14). 손대지 않은 검증 구간 없음.

규칙 (실행 전 확정, 결과를 보고 바꾸지 않음)
    종목   : 아래 ETFS 8개 (12-14 하루 거래대금 40억 원 이상인 업종·지수 ETF, 업종마다 하나 + 지수 둘)
    매수   : 14:29 1분봉 종가가 그날 첫 거래 봉 시가 대비 -1% 이하 (-15% 초과). 많이 빠진 순 최대 4개, 같은 금액
    매도   : 15:14 1분봉 종가
    비용   : 가상 장부와 같게 매수·매도 각 체결 차이 0.05% + 수수료 0.015%, 거래세 0 (왕복 약 0.13%)
    참고만 : 기준 -0.5%, -2% / 같은 시간 KODEX 200 등락을 뺀 초과 수익
판정 (실행 전 확정): 주 규칙(-1%)이 ① 거래당 평균(비용 뒤) > 0 ② 앞·뒤 반기 모두 거래당 평균 > 0 ③ 100건 이상
    셋 다 맞으면 '근거 있음', ③만 모자라면 '표본 부족', 아니면 '근거 없음'
결과: data/research/etf_close_reversal.csv (ETF·날짜별 후보, 매수 여부와 상관없이 전부)
"""
import sys

import numpy as np
import pandas as pd

from research.data import RESEARCH
from research.examples.close_reversal_market_filter import close_before, minute
from trader import marcap
from trader.kis_client import KISClient

ETFS = {'069500': 'KODEX 200', '229200': 'KODEX 코스닥150', '091160': 'KODEX 반도체', '139260': 'TIGER 200 IT',
        '305720': 'KODEX 2차전지산업', '091170': 'KODEX 은행', '102970': 'KODEX 증권', '117700': 'KODEX 건설'}
START, SLOTS, MAX_DROP, MAIN = '2025-12-15', 4, 0.15, 0.01
SLIP, FEE = 0.0005, 0.00015
OUT = RESEARCH / 'etf_close_reversal.csv'


def net(ret):
    """비용 뒤 수익률: 매수 0.05% 비싸게, 매도 0.05% 싸게, 수수료 양쪽"""
    return (1 + ret) * (1 - SLIP) / (1 + SLIP) * (1 - FEE) / (1 + FEE) - 1


assert abs(net(0) + 0.0013) < 0.0001                  # 같은 가격이면 왕복 약 -0.13%


def main():
    days = sorted(pd.read_parquet(marcap.path_of(2026), columns=['Date'])['Date'].unique().tolist()
                  + pd.read_parquet(marcap.path_of(2025), columns=['Date'])['Date'].unique().tolist())
    days = [pd.Timestamp(d).strftime('%Y%m%d') for d in days if pd.Timestamp(d) >= pd.Timestamp(START)]
    client, rows = KISClient(), []
    for i, day in enumerate(days):
        k = minute(client, '069500', day, '151500')
        m_after = close_before(k, '151500') / close_before(k, '143000') - 1 if len(k) else np.nan
        for code, name in ETFS.items():
            early, late = minute(client, code, day, '105900'), minute(client, code, day, '151500')
            traded = early[early['volume'] > 0]
            if traded.empty or late.empty:
                continue
            o, entry, exit_ = traded['open'].iloc[0], close_before(late, '143000'), close_before(late, '151500')
            rows.append({'day': day, 'code': code, 'name': name, 'drop': entry / o - 1, 'entry': entry, 'exit': exit_,
                         'ret': exit_ / entry - 1, 'mkt_after': m_after})
        if i % 20 == 0:
            print(f'{day} 까지 {i + 1}/{len(days)}일', flush=True)
    t = pd.DataFrame(rows).dropna(subset=['ret'])
    t.to_csv(OUT, index=False, encoding='utf-8')
    judge(t)


def picks(t, th):
    c = t[(t['drop'] <= -th) & (t['drop'] > -MAX_DROP)].sort_values('drop')
    return c.groupby('day').head(SLOTS).assign(net=lambda x: net(x['ret']), excess=lambda x: x['ret'] - x['mkt_after'])


def judge(t):
    mid = sorted(t['day'].unique())[t['day'].nunique() // 2]
    print(f'\nETF {t["code"].nunique()}개, {t["day"].nunique()}일 ({t["day"].min()} ~ {t["day"].max()}), 반기 경계 {mid}')
    print('기준     거래  비용 전   비용 뒤   승률  시장 뺀 초과  앞 반기   뒤 반기')
    res = {}
    for th in (0.005, MAIN, 0.02):
        p = picks(t, th)
        h = [p[p['day'] < mid]['net'].mean(), p[p['day'] >= mid]['net'].mean()]
        res[th] = (p, h)
        print(f'-{th:.1%}{len(p):>7}{p["ret"].mean():>+9.2%}{p["net"].mean():>+9.2%}{(p["net"] > 0).mean():>7.0%}'
              f'{p["excess"].mean():>+11.2%}{h[0]:>+10.2%}{h[1]:>+9.2%}')
    p, h = res[MAIN]
    print('\nETF별 (주 규칙):')
    print(p.groupby('name').agg(n=('net', 'size'), gross=('ret', 'mean'), net=('net', 'mean')).round(4).to_string())
    ok12 = p['net'].mean() > 0 and all(x > 0 for x in h)
    verdict = '근거 있음' if ok12 and len(p) >= 100 else ('표본 부족' if ok12 else '근거 없음')
    print(f'\n판정 (-1%): {verdict} (거래당 비용 뒤 {p["net"].mean():+.2%}, 반기 {h[0]:+.2%} / {h[1]:+.2%}, {len(p)}건)')


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '--judge':
        judge(pd.read_csv(OUT, dtype={'day': str, 'code': str}))
    else:
        main()
