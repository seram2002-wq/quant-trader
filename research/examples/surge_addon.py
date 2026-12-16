"""급등주 추가 매수: 오를 때 더 사기(추격) · 내릴 때 더 사기(물타기)가 나은가, 된다면 어떤 조건에서 (53절) — 2026-12-16

    python -m research.examples.surge_addon

24절 재현 거래(15:00 매수, 매수가 = 그날 종가), 탐색 2016 ~ 2019 · 검증 2020 ~ 2024. 실행 전 확정:
    추가 매수: 보유 중(매수 다음 날 ~ 매도 전날) 종가가 처음으로 기준에 닿은 날 종가에 처음과 같은 금액을 한 번 더 산다
        추격 +3% / +5% / +10%,  물타기 −3% / −5%   (매수가 대비. 손절은 −7%라 그 위)
    매도: 처음 규칙 그대로(손절선은 처음 매수가 기준), 추가분도 같은 날 같은 가격에 판다  ← 근사
    결과: 추가분 수익(비용 포함)과, 거래 전체(처음 + 추가) 투입 금액 대비 수익
    인정: 추가분 평균 수익 > 0, 매수일로 묶은 t가 탐색 ≥ 2.5, 검증 ≥ 2 (같은 부호)
    조건 찾기(규칙성): 규칙마다 추가하는 날의 특징 하나씩, 3분위(또는 범주)로 나눠 추가분 평균 수익
        특징 = 매수 뒤 며칠째, 그날 등락, 그날 거래량 ÷ 20일 평균, 그날 외국인 순매수 비율, 시총 크기, 국면, 60일 수익률, PBR
        인정 = 그 칸의 추가분 평균 > 0, 탐색 t ≥ 3, 검증 t ≥ 2 (칸 수가 많아 탐색을 엄격하게)
"""
import numpy as np
import pandas as pd

from research.data import load_panel
from research.evaluate import VALID
from research.examples.surge_foreign import flow_matrix
from research.examples.surge_prism import FEE, SLIP, TAX, build, simulate
from research.examples.surge_trigger_assoc import tstat  # noqa: F401  (같은 묶음 t 방식 참고용)

PERIODS = {'탐색': ('2016-01-01', '2019-12-31'), '검증': VALID}
RULES = {'추격 +3%': 0.03, '추격 +5%': 0.05, '추격 +10%': 0.10, '물타기 −3%': -0.03, '물타기 −5%': -0.05}
BUY, SELL = (1 + SLIP) * (1 + FEE), (1 - SLIP) * (1 - FEE - TAX)


def mean_t(y, day):
    """평균과 매수일로 묶은 t (평균이 0인가)"""
    y, day = np.asarray(y, float), np.asarray(day)
    if len(y) < 20:
        return np.nan, np.nan
    e = y - y.mean()
    s = pd.Series(e).groupby(day).sum().to_numpy()
    return y.mean(), y.mean() / (np.sqrt((s ** 2).sum()) / len(y))


def add_day(closes, ref, k):
    """closes[0] = 매수 다음 날 … 매도 전날 종가. 처음 기준에 닿은 위치 (없으면 None)"""
    hit = closes >= ref * (1 + k) if k > 0 else closes <= ref * (1 + k)
    return int(np.argmax(hit)) if hit.any() else None


def self_check():
    c = np.array([101., 104, 99, 96])
    assert add_day(c, 100, 0.03) == 1 and add_day(c, 100, -0.03) == 3 and add_day(c, 100, 0.10) is None
    y = np.r_[np.full(50, 0.01), np.full(50, 0.03)]
    m, t = mean_t(y, np.arange(100))
    assert abs(m - 0.02) < 1e-12 and t > 10


def main():
    self_check()
    p = load_panel('2015-06-01', VALID[1])
    d = build(p)
    C, V, VMA = d['C'], d['V'], d['VMA']
    F = flow_matrix(p.dates, p.codes, '외국인')
    ret, kmc = p.ret.to_numpy(), p.mcap.to_numpy()
    pbr = p.krx['pbr'].reindex(index=p.dates, columns=p.codes).to_numpy(float)
    reg = [['강한 상승', '보통 상승', '횡보', '보통 하락', '강한 하락'][int(x)] for x in d['reg']]
    legs = []
    for label, (a, b) in PERIODS.items():
        days = np.where((p.dates >= pd.Timestamp(a)) & (p.dates <= pd.Timestamp(b)))[0]
        _, trades = simulate(days, d, 'D', 'P')
        size_cut = np.quantile([kmc[e, c] for *_, e, c in trades], [1 / 3, 2 / 3])
        for r, held, why, _, e, c in trades:
            ref = C[e, c]
            exit_px = (1 + r) * ref * BUY / SELL
            closes = C[e + 1:e + held, c]                       # 매수 다음 날 ~ 매도 전날
            for name, k in RULES.items():
                i = add_day(closes, ref, k) if len(closes) else None
                row = {'period': label, 'rule': name, 'entry': p.dates[e], 'r': r, 'added': i is not None}
                if i is not None:
                    t = e + 1 + i
                    row |= {'leg': exit_px * SELL / (C[t, c] * BUY) - 1, '며칠째': '1일' if i == 0 else ('2 ~ 3일' if i <= 2 else '4일 이상'),
                            '그날 등락': ret[t, c], '거래량비': V[t, c] / VMA[t - 1, c] if VMA[t - 1, c] > 0 else np.nan,
                            '외국인': F[t, c] / V[t, c] if V[t, c] > 0 else np.nan,
                            '크기': ['소형', '중형', '대형'][int(np.searchsorted(size_cut, kmc[e, c]))], '국면': reg[e],
                            '60일 수익률': C[e, c] / C[e - 60, c] - 1, 'PBR': pbr[e, c], '처음 매도': why}
                legs.append(row)
    L = pd.DataFrame(legs)

    print('1 규칙별 결과 (추가분 = 추가로 산 몫, 전체 = 처음 + 추가 투입 금액 대비)')
    print(f'{"규칙":<10}{"구간":<5}{"추가 비율":>8}{"추가분 평균":>11}{"t":>6}{"추가분 승률":>10}{"거래당(원래)":>12}{"거래당(추가 포함)":>15}  인정')
    verdict = {}
    for name in RULES:
        ts = []
        for label in PERIODS:
            x = L[(L.rule == name) & (L.period == label)]
            a = x[x.added]
            m, t = mean_t(a.leg, a.entry)
            ts.append((m, t))
            both = (x.r.sum() + a.leg.sum()) / (len(x) + len(a))      # 투입 1단위당
            print(f'{name:<10}{label:<5}{len(a) / len(x):>8.0%}{m:>+11.2%}{t:>6.1f}{(a.leg > 0).mean():>10.0%}{x.r.mean():>+12.2%}{both:>+15.2%}')
        verdict[name] = ts[0][0] > 0 and ts[1][0] > 0 and ts[0][1] >= 2.5 and ts[1][1] >= 2
        print(f'{"":<10}→ {"예" if verdict[name] else "아니요"}')

    print('\n2 조건별 추가분 평균 (탐색 / 검증, 괄호는 건수·t). ★ = 인정(평균 > 0, 탐색 t ≥ 3, 검증 t ≥ 2)')
    A = L[L.added].copy()
    for col in ('그날 등락', '거래량비', '외국인', '60일 수익률', 'PBR'):
        A[col] = A.groupby(['rule', 'period'])[col].transform(lambda s: pd.qcut(s, 3, labels=['낮음', '중간', '높음'], duplicates='drop')).astype(str)
    found = []
    for name in RULES:
        print(f'\n[{name}]')
        for col in ('며칠째', '그날 등락', '거래량비', '외국인', '크기', '국면', '60일 수익률', 'PBR'):
            cells = []
            for val in sorted(A.loc[A.rule == name, col].dropna().unique()):
                if val == 'nan':
                    continue
                st = [mean_t(*A[(A.rule == name) & (A.period == lb) & (A[col] == val)][['leg', 'entry']].T.to_numpy()) for lb in PERIODS]
                n = [int(((A.rule == name) & (A.period == lb) & (A[col] == val)).sum()) for lb in PERIODS]
                ok = st[0][0] > 0 and st[1][0] > 0 and st[0][1] >= 3 and st[1][1] >= 2
                found += [(name, col, val, *st[0], *st[1], *n)] if ok else []
                cells.append(f'{val} {st[0][0]:+.1%}({n[0]},{st[0][1]:+.1f}) / {st[1][0]:+.1%}({n[1]},{st[1][1]:+.1f}){" ★" if ok else ""}')
            print(f'  {col:<8} ' + ' | '.join(cells))
    print(f'\n인정된 조건 {len(found)}개')
    for f in found:
        print(f'  {f[0]} · {f[1]} = {f[2]}: 탐색 {f[3]:+.2%} (t {f[4]:+.1f}, {f[7]}건) / 검증 {f[5]:+.2%} (t {f[6]:+.1f}, {f[8]}건)')


if __name__ == '__main__':
    main()
