"""'만약에' 계산 (팀 전광판 '내 복기'): 끝난 거래마다 규칙이 달랐다면 수익률이 어땠을지. GPT 없이 1분봉으로만

    python -m tools.whatif          세람 거래로 결과 몇 줄 보기 (자료 파일은 tools/artifact_export.py가 whatif.csv로 씀)

시나리오 (같은 수량, 수수료·세금은 빼고 가격만 → 모든 시나리오가 같은 기준). 장부 이름으로 전략을 보고 맞는 것만 계산 (PROFILES)
    stopN   산 다음 분부터 판 분 전까지, 산 값보다 N% 내려가면 그 값에 판다 (시가가 이미 아래면 시가)
    takeN   같은 구간에서 N% 올라가면 그 값에 판다 (시가가 이미 위면 시가)
    lateN   N분 늦게 산다 (그 분봉 종가), 파는 건 실제 그대로. N분 뒤가 판 시각 이후거나 장이 끝났으면 빈 칸
csv의 scenarios 칸 = 그 거래에 해당하는 시나리오 (그 밖의 칸은 늘 빈 칸)
들고 있던 날 중 분봉이 없는 날이 끼면 그 거래의 손절·익절은 빈 칸 (모르는 걸 0으로 채우지 않음).
장이 열린 날은 data/minute에 그날 폴더가 있는 날로 본다 (run.py가 매일 장 마감 뒤 받음).
"""
import sys

from tools import dashboard as d

SCENARIOS = {  # 이름: (화면 이름, 손절·익절 비율 또는 늦게 사는 분)
    'stop1': ('손절 -1%', -0.01), 'stop2': ('손절 -2%', -0.02), 'stop3': ('손절 -3%', -0.03),
    'stop5': ('손절 -5%', -0.05), 'stop8': ('손절 -8%', -0.08),
    'take1': ('익절 +1%', 0.01), 'take2': ('익절 +2%', 0.02), 'take3': ('익절 +3%', 0.03), 'take5': ('익절 +5%', 0.05),
    'take10': ('익절 +10%', 0.10), 'take15': ('익절 +15%', 0.15),
    'late1': ('1분 늦게 사기', 1), 'late3': ('3분 늦게 사기', 3), 'late5': ('5분 늦게 사기', 5), 'late15': ('15분 늦게 사기', 15),
}
# 장부 이름에 든 말 → 그 전략에 맞는 시나리오 (위에서부터 처음 맞는 것). 보유 기간·변동 크기에 맞춤
PROFILES = [
    ('급등주', ['stop1', 'stop2', 'take3', 'take5', 'late1', 'late3']),        # 첫 1분 진입, 몇십 분 보유
    ('장 마감 반전', ['stop1', 'stop2', 'take1', 'take2', 'late5']),          # 14:31 사서 15:15 팖
    ('밤사이', ['stop2', 'stop3', 'take2', 'take3']),                         # 마감 전 사서 다음 날 아침 팖
    ('모멘텀', ['stop5', 'stop8', 'take10', 'take15']),                       # 몇 주 보유
]
DEFAULT = ['stop2', 'stop3', 'take3', 'late15']
FIELDS = ['person', 'week', 'book', 'code', 'name', 'key', 'buy_day', 'buy_hhmm', 'sell_day', 'sell_hhmm', 'qty', 'buy',
          'sell', 'actual', 'scenarios'] + list(SCENARIOS)


def profile(book):
    return next((keys for word, keys in PROFILES if word in book), DEFAULT)


def minutes(hhmm):
    return int(hhmm[:2]) * 60 + int(hhmm[2:])


def market_days(start, end):
    return sorted(p.name for p in (d.DATA / 'minute').iterdir()
                  if p.is_dir() and p.name.isdigit() and len(p.name) == 8 and start <= p.name <= end)


def pairs(t):
    """매매 기록 → 끝난 거래 [(매수 줄, 매도 줄, 수량)]. 종목마다 먼저 산 것부터 판다 (나눠 팔면 거래도 나뉨)"""
    open_, out = {}, []
    for _, r in t.sort_values(['day', 'hhmm'], kind='stable').iterrows():
        q = open_.setdefault(r['code'], [])
        if r['side'] == 'BUY':
            q.append([r, int(r['qty'])])
            continue
        left = int(r['qty'])
        while left > 0 and q:
            b = q[0]
            n = min(left, b[1])
            out.append((b[0], r, n))
            b[1] -= n
            left -= n
            if not b[1]:
                q.pop(0)
    return out


def hold_bars(root, code, b_day, b_hm, s_day, s_hm, cache):
    """산 다음 분 ~ 판 분 전의 1분봉 [(시가, 고가, 저가)]. 분봉 없는 날이 끼면 None"""
    out = []
    for day in market_days(b_day, s_day):
        if (day, code) not in cache:
            cache[day, code] = d.bars(day, code, root)
        b = cache[day, code]
        if b is None:
            return None
        if day == b_day:
            b = b[b['hhmm'] > b_hm]
        if day == s_day:
            b = b[b['hhmm'] < s_hm]
        out += list(zip(b['open'].astype(float), b['high'].astype(float), b['low'].astype(float)))
    return out


def exit_price(bars, buy, move):
    """move < 0 이면 손절, > 0 이면 익절. 안 닿으면 None (실제 판 값 그대로)"""
    level = buy * (1 + move)
    for o, h, lo in bars:
        if move < 0 and (o <= level or lo <= level):
            return min(o, level)
        if move > 0 and (o >= level or h >= level):
            return max(o, level)
    return None


def late_buy(root, code, b_day, b_hm, s_day, s_hm, cache, mins=15):
    if (b_day, code) not in cache:
        cache[b_day, code] = d.bars(b_day, code, root)
    b = cache[b_day, code]
    if b is None:
        return None
    t = minutes(b_hm) + mins
    later = b[b['hhmm'] >= f'{t // 60:02d}{t % 60:02d}']
    if later.empty or (s_day == b_day and later['hhmm'].iloc[0] >= s_hm):
        return None
    return float(later['close'].iloc[0])


def pct(entry, exit_):
    return round((exit_ / entry - 1) * 100, 3)


def rows(persons=None, log=print):
    """모든 사람(나 포함)의 끝난 거래와 시나리오 수익률(%). 빈 칸은 ''"""
    out = []
    for person in persons or [d.ME] + [p for p in d.people() if p != d.ME]:
        root, books = d.source(person)
        cache = {}
        for book, label, *_ in books:
            for b, s, qty in pairs(d.trades(book, root)):
                buy, sell = float(b['price']), float(s['price'])
                args = (root, b['code'], b['day'], b['hhmm'], s['day'], s['hhmm'], cache)
                r = {'person': person, 'week': d.monday(s['day']), 'book': label, 'code': b['code'], 'name': b['name'],
                     'key': f"{person}|{label}|{b['code']}|{b['day']}{b['hhmm']}",
                     'buy_day': b['day'], 'buy_hhmm': b['hhmm'], 'sell_day': s['day'], 'sell_hhmm': s['hhmm'],
                     'qty': qty, 'buy': buy, 'sell': sell, 'actual': pct(buy, sell)}
                keys = profile(label)
                r['scenarios'] = ' '.join(keys)
                r.update({k: '' for k in SCENARIOS})
                path = hold_bars(*args)
                for k in keys:
                    move = SCENARIOS[k][1]
                    if k.startswith('late'):
                        late = late_buy(*args, mins=move)
                        r[k] = '' if late is None else pct(late, sell)
                    elif path is None:
                        r[k] = ''
                    else:
                        r[k] = pct(buy, exit_price(path, buy, move) or sell)
                out.append(r)
    return out


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    for r in rows([d.ME])[-10:]:
        print(r['sell_day'], r['name'], r['actual'], {k: r[k] for k in r['scenarios'].split()})
