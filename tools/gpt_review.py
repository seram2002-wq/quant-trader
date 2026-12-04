"""GPT 주간 복기 (팀 전광판 '내 복기'). 메모가 서버에 있어서 서버(VM)에서 돈다

    python -m tools.gpt_review                                   이번 주, 전광판 이름이 이어진 모든 계정
    python -m tools.gpt_review --week 20261130 --person 동균 --force   한 사람만 다시

.env (서버): OPENAI_API_KEY = 복기 전용 키 (OpenAI 쪽에서 사용 한도를 걸어 둘 것), OPENAI_MODEL (없으면 trader/gpt.py 기본)
재료 (그 사람 것만): whatif.csv의 끝난 거래와 '만약에' 수익률, 그 사람이 쓴 메모,
    owner 계정이면 살 때 GPT가 남긴 판단 근거도 (data/gpt, 주인 PC의 장부에만 있음)
결과: data/reviews/<uid>/<주>.json (서버 data/, 깃에 안 올라감). 한 사람 한 주 한 번 (--force면 다시)
돈: 사람당 주 1회 + 하루 상한 LIMIT회 (trader.gpt.ask가 묻기 전에 막음). 질문·답은 data/reviews/gpt_log에
팀원 거래와 메모가 OpenAI로 나간다 → 팀원에게 미리 말해 둘 것
"""
import argparse
import json
import sys
from datetime import datetime

from tools import auth, dashboard as d, personal, personal_api as api, whatif
from trader import gpt

OUT = personal.ROOT / 'data' / 'reviews'
LIMIT = 10
SYSTEM = ('당신은 한국 주식 단기 매매를 함께 복기하는 코치입니다. 주어진 한 사람의 한 주 거래, 규칙이 달랐다면의 계산, '
          '본인이 쓴 메모만 근거로 씁니다. 그 사람이 적은 전략 설명이 있으면 그 전략의 규칙과 의도에 비춰 평가하고, '
          '다른 사람의 매매 방식을 기준으로 삼지 마세요. 장부가 여럿이면 장부(전략)별로 나눠 말하세요. 한 주는 표본이 작으니 단정하지 말고, 숫자를 인용하세요. '
          '로직 수정 아이디어는 바로 바꿀 규칙이 아니라 과거 자료로 검증할 가설로, 검증 방법과 함께 제시하세요. 한국어로.')
SCHEMA = {
    'type': 'object',
    'properties': {
        'summary': {'type': 'string', 'description': '이번 주 한 줄 요약 (2문장 이내)'},
        'went_well': {'type': 'array', 'items': {'type': 'string'}, 'description': '잘된 점 1~3개'},
        'went_wrong': {'type': 'array', 'items': {'type': 'string'}, 'description': '아쉬운 점 1~3개'},
        'patterns': {'type': 'array', 'items': {'type': 'string'}, 'description': '메모·만약에에서 보이는 반복 패턴 0~3개'},
        'ideas': {'type': 'array', 'items': {
            'type': 'object',
            'properties': {'idea': {'type': 'string'}, 'why': {'type': 'string'}, 'how_to_test': {'type': 'string'}},
            'required': ['idea', 'why', 'how_to_test'], 'additionalProperties': False}, 'description': '검증할 가설 1~2개'},
    },
    'required': ['summary', 'went_well', 'went_wrong', 'patterns', 'ideas'],
    'additionalProperties': False,
}


def won(r, k):
    """시나리오 손익(원). 화면(artifact_page.html 내 복기)과 같은 계산"""
    v = r.get(k)
    if v in (None, ''):
        return None
    qty, buy, sell, f = float(r['qty']), float(r['buy']), float(r['sell']), 1 + float(v) / 100
    return qty * (sell - sell / f) if k.startswith('late') else qty * buy * (f - 1)


def gpt_reasons():
    """{(매수일, 종목): 살 때 GPT 판단} 주인 PC 장부의 기록 (data/gpt). 같은 날 여러 번이면 마지막"""
    out = {}
    for f in sorted((d.DATA / 'gpt').glob('*.jsonl')):
        for line in f.read_text(encoding='utf-8').splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            a, code = r.get('answer') or {}, (r.get('extra') or {}).get('code')
            if code and a.get('rationale'):
                out[f.stem, code] = f"{'매수' if a.get('enter') else '보류'} {a.get('score')}점: {a['rationale']}"
    return out


STRATEGY_FIELDS = [('strategy', '전략'), ('logic', '핵심 로직'), ('entry', '진입 조건'), ('exit', '청산·손절'), ('risk', '비용·리스크')]


def strategy_text(person, book):
    """그 사람·장부의 전략 설명 (화면 metaOf처럼: 고친 것 > 원래 것, 장부 것 > 그 사람 공통). 없으면 ''"""
    edits, base = d.store_rows('data/team/strategy', api.TEAM_STORE), d.team_data('strategy') or []
    for b in (book, None):
        for src in (edits, base):
            m = next((x for x in src if x.get('person') == person and (x.get('book') or None) == b), None)
            lines = [f'- {label}: {m[k]}' for k, label in STRATEGY_FIELDS if m and m.get(k)]
            if lines:
                return '\n'.join(lines)
    return ''


def prompt(person, week, rows, memos, reasons):
    lines = [f'{person}의 {week[:4]}-{week[4:6]}-{week[6:]} 주 끝난 거래 {len(rows)}건 (수수료·세금 빼고 가격만)']
    for book in sorted({r['book'] for r in rows}):         # 장부(전략)마다 설명과 그 전략의 만약에 합계
        mine = [r for r in rows if r['book'] == book]
        lines += ['', f'[장부 {book}: {len(mine)}건]', '전략 설명:', strategy_text(person, book) or '(적힌 설명 없음)', '만약에 합계:']
        for k, (name, _) in whatif.SCENARIOS.items():
            done = [r for r in mine if won(r, k) is not None]
            if not done:                             # 이 전략에 없는 시나리오
                continue
            real = sum(float(r['qty']) * (float(r['sell']) - float(r['buy'])) for r in done)
            what = sum(won(r, k) for r in done)
            better = sum(float(r[k]) > float(r['actual']) for r in done)
            lines.append(f'- {name}: 계산된 {len(done)}건, 실제 {real:+,.0f}원 → 만약 {what:+,.0f}원 (나아진 거래 {better}건)')
    lines += ['', '[거래]']
    for r in sorted(rows, key=lambda r: r['sell_day'] + r['sell_hhmm']):
        alt = ', '.join(f"{n} {r[k]}%" for k, (n, _) in whatif.SCENARIOS.items() if r.get(k) not in (None, ''))
        lines.append(f"- {r['buy_day'][4:]} {r['buy_hhmm']} 매수 → {r['sell_day'][4:]} {r['sell_hhmm']} 매도 {r['name']}({r['code']}) "
                     f"[{r['book']}] 실제 {r['actual']}%" + (f' | 만약: {alt}' if alt else ''))
        if memos.get(r['key']):
            lines.append(f"  메모: {memos[r['key']]}")
        if reasons.get((r['buy_day'], r['code'])):
            lines.append(f"  살 때 GPT 판단: {reasons[r['buy_day'], r['code']][:400]}")
    return '\n'.join(lines)


def review(email, role, person, week, force=False, log=print):
    """한 사람 한 주 복기를 만들어 저장. 저장한 경로 (거래가 없거나 이미 있으면 None)"""
    path = OUT / api.uid(email) / f'{week}.json'
    if path.exists() and not force:
        return None
    rows = [r for r in (d.team_data('whatif') or []) if r['person'] == person and r['week'] == week]
    if not rows:
        log(f'{person} {week}: 끝난 거래 없음')
        return None
    memos = {m['key']: m.get('text', '') for m in d.store_rows(f'data/users/{api.uid(email)}/memos', api.TEAM_STORE)
             if m.get('text')}
    reasons = gpt_reasons() if role == 'owner' else {}
    answer = gpt.ask(SYSTEM, prompt(person, week, rows, memos, reasons), SCHEMA, 'weekly_review', tag='review',
                     limit=LIMIT, extra={'person': person, 'week': week}, log_dir=OUT / 'gpt_log')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'week': week, 'person': person, 'made': datetime.now().isoformat(timespec='seconds'),
                                'trades': len(rows), **answer}, ensure_ascii=False, indent=1), encoding='utf-8')
    log(f'{person} {week}: 복기 저장 ({len(rows)}건)')
    return path


EXPLAIN_LIMIT = 30           # 서버 전체 하루 (gpt.ask가 tag별로 셈)
EXPLAIN_PER_USER = 5         # 한 사람 하루
EXPLAIN_SYSTEM = ('당신은 한국 주식 단기 매매 한 건을 같이 뜯어보는 코치입니다. 목적은 이 사람이 자기 전략 로직을 어디서 고칠지 찾는 것입니다. '
                  '주어진 전략 설명·분봉 흐름·만약에 계산·메모만 근거로, 초보도 따라오게 친절하고 자세히 설명하세요. '
                  '시각과 가격·%를 인용하고, 추측은 추측이라고 밝히세요. 전략 설명이 있으면 그 규칙대로 했는지를 먼저 봅니다. '
                  '거래 한 건으로 규칙을 바꾸라고 하지 말고, 과거 자료로 확인할 가설과 확인 방법으로 제시하세요. 한국어로.')
EXPLAIN_SCHEMA = {
    'type': 'object',
    'properties': {
        'conclusion': {'type': 'string', 'description': '한 줄 결론: 이 거래가 왜 이렇게 끝났나'},
        'story': {'type': 'string', 'description': '산 때부터 판 뒤까지 시간 순으로 무슨 일이 있었나 (4~8문장, 숫자 인용)'},
        'strategy_check': {'type': 'array', 'items': {'type': 'string'},
                           'description': '전략 규칙과 비교: 진입·청산·손절이 규칙대로였나, 어긋난 점 2~4개'},
        'causes': {'type': 'array', 'items': {
            'type': 'object',
            'properties': {'cause': {'type': 'string'}, 'evidence': {'type': 'string'},
                           'confidence': {'type': 'string', 'enum': ['높음', '중간', '낮음']}},
            'required': ['cause', 'evidence', 'confidence'], 'additionalProperties': False},
            'description': '결과를 만든 원인 후보 1~3개와 근거'},
        'what_if': {'type': 'string', 'description': '만약에 숫자가 이 거래에 대해 말하는 것 (2~3문장)'},
        'fixes': {'type': 'array', 'items': {
            'type': 'object',
            'properties': {'idea': {'type': 'string'}, 'why': {'type': 'string'}, 'how_to_test': {'type': 'string'}},
            'required': ['idea', 'why', 'how_to_test'], 'additionalProperties': False},
            'description': '로직 수정 후보 1~3개 (검증할 가설)'},
        'caution': {'type': 'string', 'description': '이 설명의 한계 (1~2문장)'},
    },
    'required': ['conclusion', 'story', 'strategy_check', 'causes', 'what_if', 'fixes', 'caution'],
    'additionalProperties': False,
}


def explain_dir(email):
    return OUT / api.uid(email) / 'explain'


def my_trade(person, key):
    """내 끝난 거래 한 줄 (whatif.csv). 남의 것이면 None"""
    return next((r for r in (d.team_data('whatif') or []) if person and r['person'] == person and r['key'] == key), None)


def price_path(r, bars):
    """분봉을 GPT가 읽을 글로: 산 날 시작~산 값, 보유 중 최고·최저, 판 뒤 그날 남은 흐름, 시각별 종가 60개 안팎"""
    b = bars['bars']
    if not b:
        return '(분봉 없음: 차트 근거 없이 설명)'
    buy, sell = float(r['buy']), float(r['sell'])
    def at(x):
        return x['day'], x['hhmm']
    def pct(v):
        return f'{(v / buy - 1) * 100:+.1f}%'
    start, end = (r['buy_day'], r['buy_hhmm']), (r['sell_day'], r['sell_hhmm'])
    hold = [x for x in b if start <= at(x) <= end] or b
    hi, lo = max(hold, key=lambda x: x['high']), min(hold, key=lambda x: x['low'])
    first = next((x for x in b if x['day'] == r['buy_day']), b[0])
    out = [f"산 값 {buy:,.0f}원, 판 값 {sell:,.0f}원 ({pct(sell)})",
           f"산 날 첫 분봉 종가 {first['close']:,.0f}원 → 산 값까지 {(buy / first['close'] - 1) * 100:+.1f}%",
           f"보유 중 최고 {hi['high']:,.0f}원({pct(hi['high'])}, {hi['day'][4:]} {hi['hhmm']}), "
           f"최저 {lo['low']:,.0f}원({pct(lo['low'])}, {lo['day'][4:]} {lo['hhmm']})"]
    after = [x for x in b if x['day'] == r['sell_day'] and at(x) > end]
    if after:
        out.append(f"판 뒤 그날: 최고 {max(x['high'] for x in after):,.0f}원, 최저 {min(x['low'] for x in after):,.0f}원, "
                   f"마지막 {after[-1]['close']:,.0f}원 ({pct(after[-1]['close'])})")
    if bars.get('missing'):
        out.append('분봉 없는 날: ' + ', '.join(bars['missing']))
    step = max(1, len(b) // 60)
    out.append('시각별 종가: ' + ', '.join(f"{x['day'][4:]} {x['hhmm']} {x['close']:,.0f}" for x in b[::step]))
    return '\n'.join(out)


def explain_prompt(person, r, path, strategy, memo, reason):
    alt = ', '.join(f"{n} {r[k]}%" for k, (n, _) in whatif.SCENARIOS.items() if r.get(k) not in (None, ''))
    lines = [f"{person}의 거래 한 건: {r['name']}({r['code']}) 장부 {r['book']}, {r['qty']}주",
             f"{r['buy_day']} {r['buy_hhmm']} 매수 → {r['sell_day']} {r['sell_hhmm']} 매도, 실제 {r['actual']}% (수수료·세금 빼고 가격만)",
             '', '[이 사람이 적은 전략 설명]', strategy or '(적힌 설명 없음: 일반적인 단기 매매 기준으로 보되 그렇다고 밝힐 것)',
             '', '[가격 흐름 (분봉)]', path, '', '[만약에]', alt or '(계산 못 함)']
    if memo:
        lines += ['', f'[본인 메모] {memo}']
    if reason:
        lines += ['', f'[살 때 GPT 판단] {reason[:600]}']
    return '\n'.join(lines)


def explain(email, role, person, key, log=print):
    """거래 한 건 설명을 만들어 저장하고 돌려줌 (있으면 저장된 것). 남의 거래면 LookupError, 상한이면 gpt.GPTError"""
    out = explain_dir(email) / f'{api.pid(key)}.json'
    if out.exists():
        return json.loads(out.read_text(encoding='utf-8'))
    r = my_trade(person, key)
    if not r:
        raise LookupError('내 거래가 아닙니다')
    today = datetime.now().date()
    made = sum(datetime.fromtimestamp(f.stat().st_mtime).date() == today for f in explain_dir(email).glob('*.json'))
    if made >= EXPLAIN_PER_USER:
        raise gpt.GPTError(f'오늘 설명은 {EXPLAIN_PER_USER}번까지입니다 (내일 다시)')
    memo = next((m.get('text') for m in d.store_rows(f'data/users/{api.uid(email)}/memos', api.TEAM_STORE)
                 if m.get('key') == key), '')
    reason = gpt_reasons().get((r['buy_day'], r['code'])) if role == 'owner' else None
    text = explain_prompt(person, r, price_path(r, personal.trade_bars(r['code'], r['buy_day'], r['sell_day'], d.DATA)),
                          strategy_text(person, r['book']), memo, reason)
    answer = gpt.ask(EXPLAIN_SYSTEM, text, EXPLAIN_SCHEMA, 'trade_explain', tag='explain', limit=EXPLAIN_LIMIT,
                     extra={'person': person, 'key': key}, timeout=100, log_dir=OUT / 'gpt_log')
    res = {'key': key, 'made': datetime.now().isoformat(timespec='seconds'), **answer}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf-8')
    log(f'{person} {key}: 설명 저장')
    return res


def main(argv=None):
    sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser(prog='python -m tools.gpt_review', description='GPT 주간 복기')
    ap.add_argument('--week', default=d.monday(datetime.now().strftime('%Y%m%d')), help='그 주 월요일 YYYYMMDD')
    ap.add_argument('--person', help='이 이름만')
    ap.add_argument('--force', action='store_true', help='이미 있어도 다시 (돈이 다시 나감)')
    a = ap.parse_args(argv)
    failed = 0
    for email, _, role in auth.users():
        person = auth.person_of(email)
        if not person or (a.person and person != a.person):
            continue
        try:
            review(email, role, person, a.week, a.force)
        except gpt.GPTError as ex:
            failed += 1
            print(f'{person} {a.week}: 실패 {ex}')
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
