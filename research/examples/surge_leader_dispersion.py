"""주도 업종 급등주는 '쏠림 장'에서만 통하나 — 2026-12-15

    python -m research.examples.surge_leader_dispersion

왜: 31절에서 주도 업종만 사는 규칙이 2012 ~ 2024 평균으로 탈락. 실전 3주는 지수가 빠지는데 일부 업종에만 돈이 몰린 장.
    업종 모멘텀은 업종 간 수익률 차이가 클 때 잘 통한다는 연구(Moskowitz·Grinblatt 1999 계열)에 따라 쏠림 정도로 나눠 봄.
자료·매매: 31절 L-A와 같음 (surge_prism.build(p, only=6), 주도 업종 점수 순, 하루 최대 3종목). 봉인 전 구간만

쏠림 정도 (실행 전 확정)
    그날까지 20거래일 업종 평균 수익률(시총 5000억 이상 종목끼리, 주도 업종 판정과 같은 표)에서 1등 업종 - 업종 중앙값
    '쏠림 장' = 그 값이 직전 750거래일(최소 120일) 중 상위 1/3 이상인 날 (그날 종가에 사므로 그날까지 자료만 씀)
측정 방식: L-A 시뮬레이션의 거래를 매수일의 쏠림 정도로 나눔 (쏠림 장에서만 샀다면 빈 자리가 달라지는 효과는 무시)
    shortcut: 실제로 쏠림 장에만 사는 시뮬레이션은 아님. 근거가 나오면 그 규칙으로 다시 돌림
판정 (실행 전 확정): 쏠림 장 거래가 탐색 2012~2019, 검증 2020~2024 모두 ① 거래당 평균(비용 뒤) > 0 ② 100건 이상
    → '근거 있음', 아니면 '근거 없음'
참고만: 쏠림 1/3씩 세 칸, 시장 국면 5개별 거래당 평균
"""
import numpy as np
import pandas as pd

from research.data import load_panel
from research.evaluate import SEARCH, VALID
from research.examples.surge_prism import REGIMES, build, self_check, simulate
from research.examples.surge_leader import LEADER


def dispersion(p):
    C = p.idx
    r20 = C / C.shift(20) - 1
    sec = pd.Series(p.sector).reindex(p.codes)
    big = p.eligible & (p.mcap >= 5e11)
    sec_ret = r20.where(big).T.groupby(sec.values).mean().T
    return sec_ret.max(axis=1) - sec_ret.median(axis=1)


def main():
    self_check()
    p = load_panel('2011-01-01', VALID[1])
    d = build(p, only=LEADER)
    disp = dispersion(p)
    lo = disp.rolling(750, min_periods=120).quantile(1 / 3)
    hi = disp.rolling(750, min_periods=120).quantile(2 / 3)
    band = pd.Series(np.where(disp >= hi, '쏠림 큼', np.where(disp >= lo, '중간', '쏠림 작음')), index=p.dates).where(hi.notna())
    ok = []
    for label, (a, b) in (('탐색', SEARCH), ('검증', VALID)):
        days = np.where((p.dates >= a) & (p.dates <= b))[0]
        _, trades = simulate(days, d, 'A', 'P')
        t = pd.DataFrame(trades, columns=['ret', 'held', 'why', 'trig', 'entry', 'code'])
        t['day'] = p.dates[t['entry'].to_numpy()]
        t['band'] = band.reindex(t['day']).to_numpy()
        t['regime'] = [REGIMES[int(d['reg'][i])] for i in t['entry']]
        print(f'\n{label} {a[:4]}~{b[:4]}: 거래 {len(t)}건, 거래당 {t["ret"].mean():+.2%}')
        print('  쏠림별:  ' + ' / '.join(f'{k} {len(g)}건 {g["ret"].mean():+.2%} 승 {(g["ret"] > 0).mean():.0%}'
                                         for k, g in t.groupby('band')))
        print('  국면별:  ' + ' / '.join(f'{k} {len(g)}건 {g["ret"].mean():+.2%}' for k, g in t.groupby('regime')))
        h = t[t['band'] == '쏠림 큼']
        ok.append(h['ret'].mean() > 0 and len(h) >= 100)
    print(f'\n판정 (쏠림 큼): {"근거 있음" if all(ok) else "근거 없음"}')


if __name__ == '__main__':
    main()
