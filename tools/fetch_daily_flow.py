"""종목별 일별 외국인 순매수 받기 (한국거래소, 연구용) — 2026-12-15

    python tools/fetch_daily_flow.py [시작 연도 (기본 2016)] [끝 연도 (기본 2024)] [투자자 (기본 외국인, 예: 기관합계)]

하루 한 번 요청하면 그날 전 종목이 온다 (pykrx get_market_net_purchases_of_equities, 하루 ≈ 0.7초).
달마다 data/research/flow_daily/YYYYMM_외국인.parquet 하나 (date, ticker, 매도·매수·순매수 거래량·거래대금).
이미 있는 달은 건너뛰므로 끊겨도 다시 실행하면 이어 받는다. 2025년 이후는 봉인 구간이라 기본으로 받지 않는다.
.env에 KRX_ID, KRX_PW 필요 (fetch_research_data.py와 같음). 세션이 끝나면 pykrx가 다시 로그인한다.
"""
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / '.env', override=True)       # pykrx가 import될 때 KRX_ID, KRX_PW를 읽으므로 먼저

import pandas as pd                             # noqa: E402
from trader import marcap                       # noqa: E402

OUT = ROOT / 'data' / 'research' / 'flow_daily'
INVESTOR = '외국인'


def trading_days(y0, y1):
    days = []
    for y in range(y0, y1 + 1):
        days += list(pd.read_parquet(marcap.path_of(y), columns=['Date'])['Date'].unique())
    return sorted(pd.to_datetime(days))


def fetch_day(stock, day, investor=INVESTOR):
    for attempt in range(3):
        try:
            df = stock.get_market_net_purchases_of_equities(day, day, 'ALL', investor)
            if df is not None and not df.empty:
                df = df.drop(columns=['종목명'], errors='ignore')
                df.index.name = 'ticker'
                df = df.reset_index()
                df.insert(0, 'date', pd.Timestamp(day))
                return df
            print(f'  {day} 빈 결과, 다시 시도', flush=True)
        except Exception as ex:                  # 사이트 응답 오류는 잠시 뒤 다시
            print(f'  {day} 실패 ({ex}), 다시 시도', flush=True)
        time.sleep(5 * (attempt + 1))
    return None


def main():
    y0 = int(sys.argv[1]) if len(sys.argv) > 1 else 2016
    y1 = int(sys.argv[2]) if len(sys.argv) > 2 else 2024
    investor = sys.argv[3] if len(sys.argv) > 3 else INVESTOR    # 예: 기관합계
    from pykrx import stock
    from pykrx.website.comm import auth
    if auth.get_auth_session() is None:
        sys.exit('한국거래소 로그인이 안 됩니다 (.env의 KRX_ID, KRX_PW 확인)')
    OUT.mkdir(parents=True, exist_ok=True)
    days = pd.Series(trading_days(y0, y1))
    months = days.groupby(days.dt.strftime('%Y%m'))
    started = time.time()
    for n, (m, ds) in enumerate(months, 1):
        path = OUT / f'{m}_{investor}.parquet'
        if path.exists():
            continue
        parts, missing = [], []
        for d in ds:
            df = fetch_day(stock, d.strftime('%Y%m%d'), investor)
            (parts.append(df) if df is not None else missing.append(d.strftime('%Y%m%d')))
            time.sleep(0.3)
        if missing:                              # 빠진 날이 있으면 저장하지 않음 → 다음 실행 때 그 달을 다시
            print(f'{m}: {len(missing)}일 못 받음 ({", ".join(missing[:5])}) → 저장 안 함', flush=True)
            continue
        pd.concat(parts, ignore_index=True).to_parquet(path, index=False)
        print(f'{m} 완료 ({n}/{len(months)}, {len(ds)}일, 누적 {(time.time() - started) / 60:.0f}분)', flush=True)
    print('끝')


if __name__ == '__main__':
    main()
