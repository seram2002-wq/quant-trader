"""모멘텀 + 저변동성 + 복권 종목 빼기 (월 1회 교체, 가상 장부 관찰용) — 2026-12-16

연구 58절 B + MAX 필터 그대로 (docs/backtest_summary.md 58 · 60절). 봉인 구간 점검은 코스피 + 5%p 기준에 못 미쳐 탈락,
사용자 결정으로 관찰용으로 올림 (연 +36.9%, 낙폭 −21%, 코스피 +53.9% · −48%).

v1 규칙 (실행 전 확정, 바꾸면 v2)
    점수    : 12-1 모멘텀 순위와 1년 저변동성 순위의 평균 (research.factors.combine)
    거르기  : 그날 시총 상위 300 안에서 MAX(최근 21거래일 최대 하루 상승률) 상위 20%는 점수를 비움
    범위    : 보통주(research 자료 기준), 20일 평균 거래대금 10억 이상, 시가총액 상위 200
    순위    : 업종 안 순위 (research.engine.rank_in_groups)
    보유    : 20종목, 종목당 자금의 4.75% (95% ÷ 20). 보유 종목은 40위 안이면 계속 보유, 빈자리는 순위대로
    교체    : 매달 첫 거래일 장 마감 뒤 순위표를 만들고(run.py 장 마감 처리) 다음 거래일 15:05에 교체
              (백테스트는 21거래일마다, 점수는 2거래일 늦게. 여기선 달 단위, 1거래일 늦게)
    매수 제외: 관리종목, 투자경고 이상, 거래정지 (KIS 현재가의 종목 상태)
    shortcut: 순위표의 종목 범위·업종은 연구용 자료(marcap + 거래소 보충, sector.csv)를 그대로 씀. 업종 파일이 11-20 기준이라 그 뒤 상장 종목은 업종 '기타'
"""
import json
from datetime import date
from pathlib import Path

import numpy as np

from strategies.base import Strategy
from strategies.multi_factor import BAD_STATUS, BAD_WARN

N, HOLD, SIZE, MIN_VALUE = 20, 40, 200, 1e9
DIR = Path(__file__).resolve().parent.parent / 'data' / 'paper_momentum_max'
PICKS = DIR / 'picks.json'


def rank_table(p, held=()):
    """research Panel의 마지막 날 기준 순위표 [{'code','name','sector','rank','score'}] (업종 안 순위 높은 순)"""
    from research import factors as f
    from research.engine import rank_in_groups
    from research.examples.lottery_max import max_ret
    from research.examples.momentum_max_filter import lottery_mask
    score = f.combine(f.momentum(p, 12, 1), f.low_volatility(p, 250)).where(lottery_mask(max_ret(p), p.mcap))
    t = -1
    s, mc, amt = score.iloc[t].to_numpy(float), p.mcap.iloc[t].to_numpy(float), p.amount20.iloc[t].to_numpy(float)
    ok = p.eligible.iloc[t].to_numpy() & (amt >= MIN_VALUE) & ~np.isnan(p.idx.iloc[t].to_numpy(float)) & ~np.isnan(mc) & ~np.isnan(s)
    codes = np.array(p.codes)
    cand = np.where(ok)[0]
    top = cand[np.argsort(-mc[cand])][:SIZE]
    pool = np.array(sorted(set(top) | {i for i, c in enumerate(codes) if c in held and ok[i]}), dtype=int)
    sec_id = {x: i for i, x in enumerate(sorted(set(p.sector.values())))}
    sec = np.array([sec_id.get(p.sector.get(codes[i], ''), -1) for i in pool])
    sc = rank_in_groups(s[pool], sec)
    order = np.argsort(-sc, kind='stable')
    return [{'code': codes[pool[j]], 'name': p.names.get(codes[pool[j]], codes[pool[j]]),
             'sector': p.sector.get(codes[pool[j]], '?'), 'rank': r + 1, 'score': round(float(sc[j]), 4)}
            for r, j in enumerate(order)]


def choose(table, holdings, n=N, hold=HOLD):
    """보유 종목은 hold위 안이면 남기고, 빈자리는 n위 안에서 순위대로 (research.engine.backtest와 같은 규칙)"""
    rank = {x['code']: x['rank'] for x in table}
    keep = sorted((c for c in holdings if rank.get(c, 10 ** 9) <= hold), key=rank.get)[:n]
    for x in table:
        if len(keep) >= n or x['rank'] > n:
            break
        if x['code'] not in keep:
            keep.append(x['code'])
    return keep


def build(log=print, today=None):
    """순위표를 만들어 picks.json에 저장 (보유 종목은 장부 state.json에서)"""
    from research.data import load_panel
    today = today or date.today()
    held = {}
    state = DIR / 'state.json'
    if state.exists():
        held = json.loads(state.read_text(encoding='utf-8')).get('positions', {})
    p = load_panel(f'{today.year - 2}-01-01')
    table = rank_table(p, held)
    DIR.mkdir(parents=True, exist_ok=True)
    out = {'month': today.strftime('%Y%m'), 'base': f'{p.dates[-1]:%Y-%m-%d}', 'made': today.isoformat(), 'table': table[:3 * HOLD]}
    tmp = PICKS.with_suffix('.tmp')
    tmp.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    tmp.replace(PICKS)
    log(f'모멘텀 MAX 순위표 : {out["base"]} 종가 기준, {len(table)}종목 중 상위 {len(out["table"])}개 저장')
    return out


def ensure(log=print, today=None):
    """이번 달 순위표가 없으면 만든다 (run.py 장 마감 처리에서 매일 부름 → 달의 첫 거래일 장 마감 뒤에 만들어짐)"""
    today = today or date.today()
    if PICKS.exists() and json.loads(PICKS.read_text(encoding='utf-8')).get('month') == today.strftime('%Y%m'):
        return None
    return build(log, today)


class MomentumMax(Strategy):
    name = '모멘텀 MAX'
    VERSION = 'v1'
    buy_window = (-25, -15)     # 평소 15:05 ~ 15:15
    intraday_exit = False
    rebalance_time = -25        # 평소 15:05
    hold_overnight = True
    quiet = True                # 한 달에 한 번 바뀌는 전략이라 슬랙은 매수·매도만
    report_move = None

    def targets(self, client, holdings, max_positions):
        if not PICKS.exists():
            return ([{'code': c, 'name': x.get('name', c), 'kind': 'stock', 'reason': '순위표 없음, 유지'} for c, x in holdings.items()],
                    '순위표가 아직 없어 보유 종목 그대로 (장 마감 뒤 만들어짐)')
        picks = json.loads(PICKS.read_text(encoding='utf-8'))
        table = picks['table']
        info = {x['code']: x for x in table}
        chosen, blocked = [], {}
        for c in choose(table, holdings, n=min(N, max_positions)):
            x = info[c]
            if c not in holdings:
                q = client.get_price(c)
                if q.get('status') in BAD_STATUS or q.get('warn') in BAD_WARN:
                    blocked[x['name']] = f'종목 상태 {q.get("status")}/{q.get("warn")}'
                    continue
            chosen.append({'code': c, 'name': x['name'], 'kind': 'stock', 'reason': f'{x["rank"]}위 ({x["sector"]}), {picks["base"]} 기준'})
        new = [x['name'] for x in chosen if x['code'] not in holdings]
        out = [holdings[c].get('name', c) for c in holdings if c not in {x['code'] for x in chosen}]
        lines = [f'종목 교체 : {picks["base"]} 종가 기준 순위표, {len(chosen)}종목',
                 '매수 : ' + (', '.join(new) or '없음'), '매도 : ' + (', '.join(out) or '없음')]
        if blocked:
            lines.append('매수 제외 : ' + ', '.join(f'{n}({w})' for n, w in blocked.items()))
        return chosen, '\n'.join(lines)


if __name__ == '__main__':
    build()
