"""2차: 매도를 학습 목표와 같게 (N일 보유 뒤 종가, 손절·트레일링 없음). 10개 칸을 하루씩 엇갈려 돌림
선택 규칙 (실행 전 확정): 2014~2019 연 수익이 가장 높은 (점수, 종목 수) 하나 → 2020~2024 판정 (passes)
주의: 2020~2024는 1차(wf.py)에서 이미 한 번 봤음"""
import sys
import numpy as np
import pandas as pd
from research.examples.surge_ml.common import load
from research.engine import stats_of
from research.evaluate import passes

D = load(sys.argv[1])
d, dates, kospi = D['d'], D['dates'], D['kospi']
C = pd.DataFrame(d['C'], index=dates).ffill(limit=5).to_numpy()            # 상장폐지 뒤 며칠은 마지막 가격
COST = (1 + 0.0005) * (1 + 0.00015) / ((1 - 0.0005) * (1 - 0.00015 - 0.002)) - 1
H = 10
PERIODS = {'앞': ('2014-01-01', '2019-12-31'), '뒤': ('2020-01-01', '2024-12-31')}
SC = {'ML y10': np.load(sys.argv[1].replace('data.pkl', 'score_y10.npy')), '규칙 점수': d['comp']}
from research.examples.surge_ml import wf_scores  # noqa: E402  (y5 점수)
SC['ML y5'] = wf_scores.get('y5', sys.argv[1])


def run(score, k, period):
    a, b = PERIODS[period]
    days = np.where((dates >= a) & (dates <= b))[0]
    sleeves = np.ones(H)
    hold = [None] * H                                  # (종목 번호들, 매수 가격)
    curve, rets = [], []
    for j, t in enumerate(days):
        s = j % H
        if hold[s] is not None:                         # 이 칸의 보유를 오늘 종가에 정리
            cs, px = hold[s]
            r = np.nanmean(C[t, cs] / px - 1) if len(cs) else 0.0
            if len(cs):
                rets.extend(list(C[t, cs] / px - 1 - COST))
            sleeves[s] *= (1 + r) / (1 + COST) if len(cs) else 1
            hold[s] = None
        row = score[t]
        cand = np.where(~np.isnan(row))[0]
        pick = cand[np.argsort(-row[cand])][:k] if len(cand) else cand
        pick = pick[~np.isnan(C[t, pick])]
        hold[s] = (pick, C[t, pick])
        val = []
        for i in range(H):                              # 칸별 평가액
            if hold[i] is None or not len(hold[i][0]):
                val.append(sleeves[i])
            else:
                val.append(sleeves[i] * np.nanmean(C[t, hold[i][0]] / hold[i][1]))
        curve.append(np.mean(val))
    s_, k_ = stats_of(pd.Series(curve, index=dates[days])), stats_of(kospi.iloc[days])
    rr = np.array(rets)
    return s_, k_, len(rr), np.nanmean(rr), np.nanmean(rr > 0)


res = []
print(f'{H}일 보유, 왕복 비용 {COST:.2%} | 2014~2019 연 / 낙폭 / 거래 / 거래당')
for name, sc in SC.items():
    for k in (3, 5, 10):
        s, kk, n, m, w = run(sc, k, '앞')
        res.append(((name, k), s['cagr']))
        print(f'  {name} 상위 {k} | {s["cagr"]:+.1%} / {s["mdd"]:.0%} / {n} / {m:+.2%} 승 {w:.0%}  (코스피 {kk["cagr"]:+.1%} / {kk["mdd"]:.0%})')
best = max([x for x in res if x[0][0] != '규칙 점수'], key=lambda x: x[1])[0]
print(f'\n고른 설정: {best}')
ok = []
for per, extra in (('앞', 0.0), ('뒤', 0.05)):
    s, kk, n, m, w = run(SC[best[0]], best[1], per)
    ok.append(passes(s, kk, extra))
    print(f'  {PERIODS[per][0][:4]}~{PERIODS[per][1][:4]}: 연 {s["cagr"]:+.1%}, 낙폭 {s["mdd"]:.0%}, 샤프 {s["sharpe"]:.2f}, 거래 {n}, 거래당 {m:+.2%}, 승률 {w:.0%}'
          f' | 코스피 연 {kk["cagr"]:+.1%}, 낙폭 {kk["mdd"]:.0%} | 통과 {"예" if ok[-1] else "아니요"}')
s, kk, n, m, w = run(SC['규칙 점수'], best[1], '뒤')
print(f'  (비교) 규칙 점수 같은 방식 2020~2024: 연 {s["cagr"]:+.1%}, 낙폭 {s["mdd"]:.0%}, 거래당 {m:+.2%}')
print(f'판정: {"통과" if all(ok) else "탈락"}')
