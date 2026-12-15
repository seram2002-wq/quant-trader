"""프리즘(dragon1086/prism-insight) 급등주 규칙의 일봉 재현 — 2026-11-29

    python -m research.examples.surge_prism

GPT 판단(주도 업종·종목 보고서·매수 점수)은 빼고, 코드로 옮길 수 있는 규칙만 시험한다.
후보는 결과를 보기 전에 정한 8개(순위 4 × 국면 2)뿐이다. 결과를 보고 숫자를 바꾸지 않는다.
2025년 이후는 불러오지도 않는다. 판정은 evaluate.passes (탐색 코스피 이상, 검증 코스피 + 5%p, 둘 다 낙폭 작게).
결과: docs/backtest_summary.md 24절

규칙 출처: 프리즘 docs/TRIGGER_BATCH_ALGORITHMS.md, cores/oneil_fallback.py, cores/agents/trading_agents.py
(코드를 가져오지 않고 문서의 숫자로 다시 씀)

공통 (미리 고정)
    가격      : 수정 가격 (swing_event.py와 같은 방식). 거래대금·시가총액은 그날 값
    종목 범위 : 보통주, 거래대금 100억 이상, 시가총액 5000억 이상, 등락률 ±15% 이내
    신호·진입 : 그날 일봉으로 신호 → 그날 종가에 매수 (프리즘 오후 배치 15:00 ≈ 종가로 근사)
                오전 트리거 3개도 하루 전체 일봉으로 근사 (9시 반 거래량 자료가 없음)
    트리거    : 각자 점수 상위 10종목 (점수 = 그날 범위 안 순위 백분위의 가중합, 문서의 비율)
        1 거래량 급증     전일 대비 거래량 ≥ +30%, 종가 > 시가                거래량 60 + 등락 40
        2 갭 상승         시가/전일 종가 ≥ +1%, 종가 > 시가                    갭 50 + 등락 30 + 거래량 20
        3 시총 대비 자금  종가 > 시가, 종가 ≥ 전일 종가                        거래대금/시총 50 + 거래대금 30 + 등락 20
        4 일중 상승률     등락 +3% ~ +15%                                      등락 60 + 거래대금 40
        5 마감 강도       종가 > 시가, 종가 ≥ 전일 종가                         (종가-저가)/(고가-저가) 50 + 등락 30 + 거래량 20
        6 거래량 증가 횡보 |등락| ≤ 5%, 거래량 ≥ +50%, 종가 ≥ 20일선 × 0.97       거래량 60 + 안정 40
        7 주도 업종       (GPT 대신) 지난 20일 업종 평균 수익률 상위 2업종 × 거래대금 상위 100
                          30일 수익률 30 + 거래대금 20 + 시가총액 20 (업종 신뢰도 30은 GPT 몫이라 뺌)
                          업종은 지금 상장 종목 기준이라 상장폐지 종목은 이 트리거에서 빠짐 (생존 편향)
        8 역발상 가치     횡보·약세 국면만, 거래대금 상위 50, 상승, 52주 고점 대비 -40% ~ -15%, PER·PBR 양수
                          상승 30 + 낙폭 위치 20 + 낮은 PER 30 + 낮은 PBR 20 (거래소 월말 PER·PBR)
    시장 국면 : 코스피(직접 계산) 120일선·60일선·10거래일 수익률
        강한 상승 : 120일선 위, 60일선 위, 60 > 120, 10일 +5% 초과     강한 하락 : 120일선 아래, 60 < 120, 10일 -5% 미만
        보통 상승 : 그 밖에 120일선·60일선 위                            보통 하락 : 그 밖에 120일선·60일선 아래
        횡보      : 나머지
    자금      : 최대 10종목, 종목당 매수 때 자산의 10%. 보유 중인 종목은 다시 사지 않음
    청산 (프리즘 결정론 규칙, 시간 제한 없음)
        손절      : 매수가 -7% (시가가 이미 아래면 시가, 아니면 손절가에) - 장중
        트레일링  : 매수 다음 날부터 고가로 고점 갱신, 고점 ≥ 매수가 +5%면 켜짐,
                    종가 ≤ 고점 × (상승 국면 0.92, 그 밖 0.95) × 0.995 면 종가에
        50일선    : 손실 중이고 종가 ≤ 50일선 × 0.995 면 종가에 (매수일 제외,
                    50일선 아래에서 산 종목은 매수 뒤 50일선 위 종가가 한 번 나온 뒤부터)
        추세 약화 : 매수 뒤 3일 연속 종가 하락 + 거래량 ≥ 20일 평균 + 종가 < 20일선 이면 종가에
    비용      : config의 수수료·슬리피지·매도세 (왕복 약 0.33%)

후보 8개 = 순위 4 × 국면 2
    순위 A 트리거 점수  : 여러 트리거에 걸리면 가장 높은 점수
    순위 B 상대강도     : 60거래일 수익률 높은 순
    순위 C 과열 회피    : 20일선 이격 ÷ ADR(20일 평균 (고가-저가)/종가)이 작은 순
    순위 D 프리즘 혼합  : 국면별 가중치 (트리거 점수 / 상대강도 / 과열 회피), 문서 7.3표에서 GPT 몫(agent fit)을 빼고 다시 나눔
                          과열 회피 점수 = 이격 ≤ 2 ADR이면 1, ≥ 6 ADR이면 0, 사이는 직선
    국면 P 프리즘대로   : 하루 신규 매수 최대 3종목 (모든 국면)
    국면 S 국면별 축소  : 강한 상승 3, 보통 상승 3, 횡보 2, 보통 하락 1, 강한 하락 0
빼고 간 것: GPT 매수 점수와 손익비 문턱, 업종 3종목 제한, 피라미딩, 재진입, Market Pulse 오전 휴지
"""
import numpy as np
import pandas as pd

import config
from research.data import load_panel
from research.engine import stats_of
from research.evaluate import SEARCH, VALID, passes
from research.examples.swing_event import load_high_low

N, SLOT, TOP = 10, 0.10, 10
FEE, SLIP, TAX = config.FEE_RATE, config.SLIPPAGE, config.STOCK_SELL_TAX
STOP, ACT, WICK = 0.07, 0.05, 0.005
REGIMES = ['strong_bull', 'moderate_bull', 'sideways', 'moderate_bear', 'strong_bear']
BULL = {0, 1}
CAPS = {'P': [3, 3, 3, 3, 3], 'S': [3, 3, 2, 1, 0]}
MIX = {0: (0.20, 0.30, 0.15), 1: (0.25, 0.20, 0.20), 2: (0.20, 0.15, 0.30),     # 7.3표 (agent fit 0.35 뺌)
       3: (0.15, 0.15, 0.35), 4: (0.15, 0.15, 0.35)}
TRIGGERS = ['거래량 급증', '갭 상승', '시총 대비 자금', '일중 상승률', '마감 강도', '거래량 증가 횡보', '주도 업종', '역발상 가치']


def regime_of(k):
    """코스피 지수 Series → 국면 번호 (0 강한 상승 ~ 4 강한 하락), 계산 못 하는 앞부분은 2(횡보)"""
    m60, m120 = k.rolling(60, min_periods=60).mean(), k.rolling(120, min_periods=120).mean()
    r10 = k / k.shift(10) - 1
    out = pd.Series(2, index=k.index)
    up, down = (k > m120) & (k > m60), (k < m120) & (k < m60)
    out[up] = 1
    out[down] = 3
    out[(k > m120) & (k > m60) & (m60 > m120) & (r10 > 0.05)] = 0
    out[(k < m120) & (m60 < m120) & (r10 < -0.05)] = 4
    return out.to_numpy()


def pct(x, mask):
    """mask 안에서 그날 순위 백분위 (0~1), 밖은 NaN"""
    return x.where(mask).rank(axis=1, pct=True)


def top(score, n=TOP):
    """날짜별 점수 상위 n개만 남긴 점수표 (나머지 NaN)"""
    return score.where(score.rank(axis=1, ascending=False, method='first') <= n)


def build(p, only=None):
    """수정 가격, 트리거별 점수표, 순위 재료, 국면. only: 트리거 번호 하나만 쓸 때 (주도 업종 = 6)"""
    f = (p.idx / p.close).astype('float32')
    C = p.idx.astype('float32')
    O = (p.open * f).where(p.open > 0)
    hi, lo = load_high_low(p)
    H, L = hi * f, lo * f
    V = p.volume / f
    A, M = p.amount, p.mcap
    chg = p.ret
    pc = C.shift(1)
    ma20, ma50 = C.rolling(20, min_periods=20).mean(), C.rolling(50, min_periods=50).mean()
    vr = V / V.shift(1).where(V.shift(1) > 0)
    base = p.eligible & (A >= 1e10) & (M >= 5e11) & (chg.abs() <= 0.15) & (V > 0) & O.notna()
    reg = regime_of(p.kospi)

    trig = []
    m = base & (vr >= 1.3) & (C > O)
    trig.append(top(0.6 * pct(vr, m) + 0.4 * pct(chg, m)))
    gap = O / pc - 1
    m = base & (gap >= 0.01) & (C > O)
    trig.append(top(0.5 * pct(gap, m) + 0.3 * pct(chg, m) + 0.2 * pct(vr, m)))
    m = base & (C > O) & (C >= pc)
    trig.append(top(0.5 * pct(A / M, m) + 0.3 * pct(A, m) + 0.2 * pct(chg, m)))
    m = base & (chg >= 0.03)
    trig.append(top(0.6 * pct(chg, m) + 0.4 * pct(A, m)))
    cs = (C - L) / (H - L).where(H > L)
    m = base & (C > O) & (C >= pc) & cs.notna()
    trig.append(top(0.5 * pct(cs, m) + 0.3 * pct(chg, m) + 0.2 * pct(vr, m)))
    m = base & (chg.abs() <= 0.05) & (vr >= 1.5) & (C >= 0.97 * ma20)
    trig.append(top(0.6 * pct(vr, m) + 0.4 * pct(-chg.abs(), m)))

    sec = pd.Series(p.sector).reindex(p.codes)                        # 업종 모르면 NaN
    r20 = C / C.shift(20) - 1
    big = p.eligible & (M >= 5e11)
    sec_ret = r20.where(big).T.groupby(sec.values).mean().T            # 날짜 × 업종
    best2 = sec_ret.rank(axis=1, ascending=False, method='first') <= 2
    lead = pd.DataFrame({c: best2[s] if s in best2.columns else False for c, s in sec.items()},
                        index=p.dates).fillna(False).astype(bool)
    top100 = A.where(base).rank(axis=1, ascending=False, method='first') <= 100
    r30 = C / C.shift(30) - 1
    m = base & top100 & lead
    trig.append(top(0.3 * pct(r30, m) + 0.2 * pct(A, m) + 0.2 * pct(M, m)))

    p.add_krx()
    per, pbr = p.krx.get('per'), p.krx.get('pbr')
    if per is None:
        trig.append(pd.DataFrame(np.nan, index=p.dates, columns=p.codes))
    else:
        weak = pd.DataFrame(np.repeat((reg >= 2)[:, None], len(p.codes), 1), index=p.dates, columns=p.codes)
        top50 = A.where(base).rank(axis=1, ascending=False, method='first') <= 50
        dd = C / C.rolling(250, min_periods=200).max() - 1
        m = base & weak & top50 & (chg > 0) & (dd >= -0.40) & (dd <= -0.15) & (per > 0) & (pbr > 0)
        trig.append(top(0.3 * pct(chg, m) + 0.2 * pct(-dd, m) + 0.3 * pct(-per, m) + 0.2 * pct(-pbr, m)))

    if only is not None:
        trig = [trig[only] if i == only else trig[only] * np.nan for i in range(len(trig))]
    stack = np.stack([t.to_numpy(dtype='float64') for t in trig])     # 트리거 × 날짜 × 종목
    any_t = ~np.isnan(stack).all(axis=0)
    comp = np.where(any_t, np.nanmax(np.where(np.isnan(stack), -1, stack), axis=0), np.nan)
    first = np.where(any_t, np.nanargmax(np.where(np.isnan(stack), -1, stack), axis=0), -1)
    adr = ((H - L) / C).rolling(20, min_periods=15).mean()
    ext = (C / ma20 - 1) / adr
    rs = C / C.shift(60) - 1
    arr = lambda x: x.to_numpy(dtype='float64')                       # noqa: E731
    return dict(O=arr(O), H=arr(H), L=arr(L), C=arr(C), V=arr(V), MA20=arr(ma20), MA50=arr(ma50),
                VMA=arr(V.rolling(20, min_periods=15).mean()), comp=comp, first=first, hits=~np.isnan(stack), adr=arr(adr),
                rs=arr(rs), ext=arr(ext), reg=reg)


def ranker(kind, d, t, cand):
    """후보 종목 번호 → 점수 (클수록 먼저)"""
    if kind == 'A':
        return d['comp'][t, cand]
    if kind == 'B':
        return np.nan_to_num(d['rs'][t, cand], nan=-9)
    ext = np.nan_to_num(d['ext'][t, cand], nan=99)
    if kind == 'C':
        return -ext
    w = MIX[int(d['reg'][t])]
    rs = d['rs'][t, cand]
    rs_p = pd.Series(rs).rank(pct=True).fillna(0).to_numpy()          # 후보끼리 상대강도
    ext_s = np.clip((6 - ext) / 4, 0, 1)
    return (w[0] * d['comp'][t, cand] + w[1] * rs_p + w[2] * ext_s) / sum(w)


def simulate(days, d, rank_kind, cap_kind, stop_adr=None, allow=None):
    """stop_adr: None이면 손절 −7% 고정, 숫자면 매수일 ADR × 그 배수 (4% ~ 20%로 자름, 41절)
    allow: 날짜 × 종목 True/False, False인 종목은 사지 않음 (44절 거름망)"""
    O, H, L, C, V = d['O'], d['H'], d['L'], d['C'], d['V']
    cash, pos, curve, trades = 1.0, {}, [], []

    def sell(c, px, t, why):
        nonlocal cash
        ps = pos.pop(c)
        cash += ps['units'] * px * (1 - SLIP) * (1 - FEE - TAX)
        trades.append((px * (1 - SLIP) * (1 - FEE - TAX) / (ps['ref'] * (1 + SLIP) * (1 + FEE)) - 1,
                       t - ps['t'], why, ps['trig'], ps['t'], c))

    for t in days:
        for c in [c for c in pos if np.isnan(C[t, c])]:
            sell(c, pos[c]['last'], t, '상장폐지')
        bull = int(d['reg'][t]) in BULL
        for c in list(pos):
            ps = pos[c]
            if V[t, c] <= 0 or np.isnan(C[t, c]) or ps['t'] == t:
                continue
            ps['last'] = C[t, c]
            stop = ps['ref'] * (1 - ps['stop'])
            if O[t, c] <= stop:
                sell(c, O[t, c], t, '손절')
                continue
            if L[t, c] <= stop:
                sell(c, stop, t, '손절')
                continue
            ps['peak'] = max(ps['peak'], H[t, c])
            if C[t, c] > d['MA50'][t, c]:
                ps['above50'] = True
            ps['down'] = ps['down'] + 1 if C[t, c] < C[t - 1, c] else 0
            if ps['peak'] >= ps['ref'] * (1 + ACT) and C[t, c] <= ps['peak'] * (0.92 if bull else 0.95) * (1 - WICK):
                sell(c, C[t, c], t, '트레일링')
            elif ps['above50'] and C[t, c] < ps['ref'] and C[t, c] <= d['MA50'][t, c] * (1 - WICK):
                sell(c, C[t, c], t, '50일선')
            elif ps['down'] >= 3 and V[t, c] >= d['VMA'][t, c] and C[t, c] < d['MA20'][t, c]:
                sell(c, C[t, c], t, '추세 약화')
        equity = cash + sum(ps['units'] * ps['last'] for ps in pos.values())
        cap = min(N - len(pos), CAPS[cap_kind][int(d['reg'][t])])
        cand = np.array([c for c in np.where(~np.isnan(d['comp'][t]))[0] if c not in pos and (allow is None or allow[t, c])], dtype=int)
        if cap > 0 and len(cand):
            for c in cand[np.argsort(-ranker(rank_kind, d, t, cand), kind='stable')][:cap]:
                amount = min(equity * SLOT, cash / (1 + FEE))
                if amount < equity * SLOT * 0.5:
                    break
                cash -= amount * (1 + FEE)
                px = C[t, c]
                pos[c] = {'t': t, 'ref': px, 'units': amount / (px * (1 + SLIP)), 'last': px, 'peak': px,
                          'above50': not (px < d['MA50'][t, c]), 'down': 0, 'trig': int(d['first'][t, c]),
                          'stop': STOP if stop_adr is None else float(np.clip(np.nan_to_num(stop_adr * d['adr'][t, c], nan=STOP), 0.04, 0.20))}
        curve.append(cash + sum(ps['units'] * ps['last'] for ps in pos.values()))
    return curve, trades


def self_check():
    """장난감 자료: 손절, 트레일링(국면별 폭), 50일선 예외"""
    def toy(c, h=None, lo=None, ma50=None, reg=0):
        c = np.array(c, dtype=float)[:, None]
        n = len(c)
        d = dict(O=c.copy(), H=(c if h is None else np.array(h, float)[:, None]), C=c,
                 L=(c if lo is None else np.array(lo, float)[:, None]), V=np.ones((n, 1)),
                 MA20=np.zeros((n, 1)), MA50=(np.zeros((n, 1)) if ma50 is None else np.array(ma50, float)[:, None]),
                 VMA=np.full((n, 1), 9.), comp=np.array([[1.]] + [[np.nan]] * (n - 1)), first=np.zeros((n, 1), int),
                 rs=np.zeros((n, 1)), ext=np.zeros((n, 1)), reg=np.full(n, reg))
        return simulate(range(n), d, 'A', 'P')[1]
    tr = toy([100, 100, 100], lo=[100, 92, 100])
    assert [(w, held) for _, held, w, *_ in tr] == [('손절', 1)], tr
    tr = toy([100, 110, 101.5, 100])                     # 고점 110 × 0.92 × 0.995 = 100.7 → 3일째 100에서
    assert [w for _, _, w, *_ in tr] == ['트레일링'] and tr[0][1] == 3, tr
    tr = toy([100, 110, 103.5], reg=2)                   # 횡보: 110 × 0.95 × 0.995 = 103.98 → 2일째 (상승이면 안 팜)
    assert [w for _, _, w, *_ in tr] == ['트레일링'], tr
    tr = toy([100, 97, 98, 96], ma50=[105, 105, 97, 99])   # 50일선 아래 매수 → 97 위 종가(98) 뒤 96에서
    assert [(w, held) for _, held, w, *_ in tr] == [('50일선', 3)], tr
    assert list(regime_of(pd.Series(np.r_[np.ones(130), np.linspace(1, 1.2, 10)]))[-1:]) == [0]


def main():
    self_check()
    p = load_panel('2011-01-01', VALID[1])                       # 2025년 이후는 불러오지 않음
    d = build(p)
    dist = pd.Series(d['reg']).map(dict(enumerate(REGIMES))).value_counts(normalize=True)
    print('국면 비율:', ', '.join(f'{k} {v:.0%}' for k, v in dist.items()))
    rows = []
    for rk, rname in (('A', '트리거 점수'), ('B', '상대강도'), ('C', '과열 회피'), ('D', '프리즘 혼합')):
        for ck, cname in (('P', '프리즘대로'), ('S', '국면별 축소')):
            verdict, line = [], [f'순위 {rk} {rname} × 국면 {ck} {cname}']
            for label, (a, b), extra in (('탐색', SEARCH, 0.0), ('검증', VALID, 0.05)):
                days = np.where((p.dates >= a) & (p.dates <= b))[0]
                k = stats_of(p.kospi.iloc[days])
                curve, trades = simulate(days, d, rk, ck)
                s = stats_of(pd.Series(curve, index=p.dates[days]))
                ok = passes(s, k, extra)
                verdict.append(ok)
                r = np.array([x[0] for x in trades]) if trades else np.zeros(0)
                why = pd.Series([x[2] for x in trades]).value_counts().to_dict()
                line.append(f'  {label} {a[:4]}~{b[:4]}: 연 {s["cagr"]:+.1%}, 낙폭 {s["mdd"]:.0%}, 샤프 {s["sharpe"]:.2f}'
                            f' | 코스피 연 {k["cagr"]:+.1%}, 낙폭 {k["mdd"]:.0%} | 통과 {"예" if ok else "아니요"}'
                            f'\n      거래 {len(r)}건, 승률 {np.mean(r > 0):.0%}, 평균 {r.mean():+.2%}, '
                            f'평균 보유 {np.mean([x[1] for x in trades]):.1f}일, 청산 {why}')
                if rk == 'D' and ck == 'P':                       # 측정: 트리거별 거래 성적 (후보 아님)
                    by = pd.DataFrame(trades, columns=['ret', 'held', 'why', 'trig', 'entry', 'code'])
                    g = by.groupby('trig')['ret'].agg(['count', 'mean', lambda x: (x > 0).mean()])
                    line.append('      트리거별: ' + ' / '.join(
                        f'{TRIGGERS[i]} {int(c)}건 {m:+.2%} 승 {w:.0%}' for i, (c, m, w) in g.iterrows() if i >= 0))
            line.append(f'  판정: {"통과" if all(verdict) else "탈락"}')
            rows.append('\n'.join(line))
            print(rows[-1], flush=True)


if __name__ == '__main__':
    main()
