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
          '본인이 쓴 메모만 근거로 씁니다. 한 주는 표본이 작으니 단정하지 말고, 숫자를 인용하세요. '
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
    return qty * (sell - sell / f) if k == 'late15' else qty * buy * (f - 1)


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


def prompt(person, week, rows, memos, reasons):
    lines = [f'{person}의 {week[:4]}-{week[4:6]}-{week[6:]} 주 끝난 거래 {len(rows)}건 (수수료·세금 빼고 가격만)', '', '[만약에 합계]']
    for k, (name, _) in whatif.SCENARIOS.items():
        done = [r for r in rows if won(r, k) is not None]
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
