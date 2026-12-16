"""한국거래소 전 종목 일별 시세 (FinanceData/marcap 데이터셋)

https://github.com/FinanceData/marcap
    1995년부터 매일 전 종목(상장폐지 종목 포함)의 시세, 거래대금, 시가총액, 소속부를
    연도별 파일(marcap-YYYY.parquet, 한 해 약 20MB)로 공개하고 매일 자동 갱신한다.
    거래소 발표보다 보통 1~2거래일 늦다.

data/marcap/에 내려받아 두고, 멀티팩터 전략(장중)과 backtest.py가 같이 쓴다.
가격(Close)은 수정 전 가격이라 액면분할 날에 크게 뛴다. 수익률은 거래소가 계산한
등락률(ChangesRatio, 액면분할 반영)을 이어 붙여서 구한다 (adj_index).
현금 배당은 반영되지 않는다 (배당락 날 그만큼 수익률이 낮게 잡힘).

2026-12 marcap 저장소가 사라짐 (GitHub 404, 마지막 자료 2026-12-01). 올해 파일을 못 받으면
fill_from_krx가 빠진 날을 한국거래소(pykrx, .env의 KRX_ID·KRX_PW 로그인)에서 받아 같은 형식으로 덧붙인다.
"""
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import requests

DATA_DIR = Path(__file__).resolve().parent.parent / 'data' / 'marcap'
URL = 'https://raw.githubusercontent.com/FinanceData/marcap/master/data/marcap-{year}.parquet'
COLUMNS = ['Date', 'Code', 'Name', 'Market', 'Dept', 'Close', 'ChangesRatio',
           'Volume', 'Amount', 'Marcap']
MARKETS = ('KOSPI', 'KOSDAQ', 'KOSDAQ GLOBAL')     # 코넥스 제외


def path_of(year):
    return DATA_DIR / f'marcap-{year}.parquet'


def update(years, log=print):
    """필요한 연도 파일을 내려받는다. 올해 파일은 오늘 받은 적이 없으면 다시 받는다.

    받기에 실패해도 예전 파일이 있으면 그대로 쓰고, 없으면 OSError를 일으킨다.
    """
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    this_year = date.today().year
    for year in years:
        p = path_of(year)
        fresh = p.exists() and (year < this_year or
                                datetime.fromtimestamp(p.stat().st_mtime).date() == date.today())
        if fresh:
            continue
        try:
            t = time.time()
            res = requests.get(URL.format(year=year), timeout=60)
            res.raise_for_status()
            tmp = p.with_suffix('.tmp')
            tmp.write_bytes(res.content)
            tmp.replace(p)
            log(f'marcap-{year} 받음 ({len(res.content) / 1e6:.0f}MB, {time.time() - t:.0f}초)')
        except (requests.RequestException, OSError) as ex:
            if p.exists():
                log(f'marcap-{year} 갱신 실패, 이전 파일 사용 ({ex})')
                if year == this_year:
                    try:
                        fill_from_krx(year, log)
                    except Exception as ex2:            # 거래소 자료도 못 받으면 예전 파일 그대로
                        log(f'marcap-{year} 거래소 자료로 채우기 실패 ({ex2})')
            else:
                raise OSError(f'marcap-{year} 받기 실패 : {ex}')


KRX_MARKETS = {'KOSPI': 'STK', 'KOSDAQ': 'KSQ'}
KRX_COLS = {'시가': 'Open', '고가': 'High', '저가': 'Low', '종가': 'Close', '거래량': 'Volume',
            '거래대금': 'Amount', '등락률': 'ChangesRatio', '시가총액': 'Marcap'}


def krx_day(day, old, fetch=None):
    """한국거래소 하루치를 marcap 형식으로. 휴장일이면 None.
    old: 이 파일의 예전 행 (이름·소속부를 이어 씀). fetch(day, market) → pykrx 표 (시험용으로 바꿔 끼움)
    shortcut: 소속부(관리·SPAC·환기)는 마지막으로 알던 값을 이어 씀, 새로 관리종목이 된 건 모름 (매수 직전 KIS 종목 상태로 거름)"""
    import pandas as pd
    real = fetch is None
    if real:
        from pykrx import stock
        fetch = lambda d, m: stock.get_market_ohlcv(d, market=m)      # noqa: E731
    last = old.sort_values('Date').drop_duplicates('Code', keep='last').set_index('Code')
    parts = []
    for market, mid in KRX_MARKETS.items():
        x = fetch(day.strftime('%Y%m%d'), market)
        if x is None or x.empty or x['거래량'].sum() == 0:
            return None
        x = x.rename(columns=KRX_COLS)[list(KRX_COLS.values())].rename_axis('Code').reset_index()
        x['Market'], x['MarketId'] = market, mid
        parts.append(x)
    df = pd.concat(parts, ignore_index=True)
    df['Date'] = pd.Timestamp(day)
    df['Name'] = df['Code'].map(last['Name'])
    df['Dept'] = df['Code'].map(last['Dept'])
    if real and df['Name'].isna().any():
        try:
            from pykrx import stock
            df.loc[df['Name'].isna(), 'Name'] = df.loc[df['Name'].isna(), 'Code'].map(stock.get_market_ticker_name)
        except Exception:                               # 이름을 못 받아도 시세는 씀
            pass
    return df


def fill_from_krx(year, log=print, fetch=None, today=None):
    """올해 파일의 마지막 날 다음부터 어제까지를 거래소 자료로 덧붙인다 (오늘 자료는 장 마감 뒤라도 다음 날 받음)"""
    import pandas as pd
    from dotenv import load_dotenv
    load_dotenv(DATA_DIR.parent.parent / '.env')          # pykrx가 KRX_ID·KRX_PW를 환경 변수에서 읽음
    p = path_of(year)
    old = pd.read_parquet(p)
    old['Date'] = pd.to_datetime(old['Date'])
    today = today or date.today()
    day, end = old['Date'].max().date() + timedelta(days=1), min(today - timedelta(days=1), date(year, 12, 31))
    new = []
    while day <= end:
        if day.weekday() < 5:
            x = krx_day(day, old, fetch)
            if x is not None:
                new.append(x)
        day += timedelta(days=1)
    if not new:
        return 0
    df = pd.concat([old] + new, ignore_index=True)
    tmp = p.with_suffix('.tmp')
    df.to_parquet(tmp, index=False)
    tmp.replace(p)
    log(f'marcap-{year} 거래소 자료로 {len(new)}거래일 채움 (~ {new[-1]["Date"].iloc[0]:%Y-%m-%d})')
    return len(new)


def load(start, end=None, log=print):
    """start~end 기간의 전 종목 일별 시세 (긴 표). start, end: 'YYYY-MM-DD'"""
    import pandas as pd
    end = end or date.today().isoformat()
    years = range(int(start[:4]), int(end[:4]) + 1)
    update(years, log)
    frames = []
    for y in years:
        df = pd.read_parquet(path_of(y), columns=COLUMNS)
        df = df[(df['Date'] >= start) & (df['Date'] <= end)]
        frames.append(df)
    df = pd.concat(frames, ignore_index=True)
    df['Date'] = pd.to_datetime(df['Date'])
    return df.sort_values(['Date', 'Code'], ignore_index=True)


def eligible(df):
    """보통주만: 코스피·코스닥, 우선주(코드 끝자리가 0이 아님), 스팩, 관리종목,
    투자주의환기종목, 거래 없는 날 제외"""
    dept = df['Dept'].fillna('')
    return (df['Market'].isin(MARKETS)
            & df['Code'].str[-1].eq('0')
            & ~dept.str.contains('관리|SPAC|환기')
            & ~df['Name'].fillna('').str.contains('스팩')
            & (df['Volume'] > 0))


def wide(df, column):
    """날짜 × 종목 표"""
    return df.pivot(index='Date', columns='Code', values=column)


def adj_index(df):
    """등락률을 이어 붙인 수정 가격 지수 (날짜 × 종목). 두 날짜의 비율이 그 사이 수익률"""
    ratio = wide(df, 'ChangesRatio')
    listed = wide(df, 'Close').notna()
    return (1 + ratio.fillna(0) / 100).cumprod().where(listed)


def start_for(trading_days, today=None):
    """trading_days 거래일을 넉넉히 덮는 시작 날짜"""
    today = today or date.today()
    return (today - timedelta(days=int(trading_days * 1.5) + 20)).isoformat()
