"""GPT 한 번 묻기 (OpenAI Chat Completions, JSON 스키마로 답 형식 고정) + 하루 호출 상한 + 기록

.env: OPENAI_API_KEY (필수), OPENAI_MODEL (없으면 gpt-5-mini). 키는 로그·기록에 남기지 않는다.
비용은 키 주인의 OpenAI API 계정에서 나간다 (platform.openai.com Usage). 기록: data/gpt/YYYYMMDD.jsonl
"""
import json
import os
import time
from datetime import datetime
from pathlib import Path

import requests

API_URL = 'https://api.openai.com/v1/chat/completions'
DEFAULT_MODEL = 'gpt-5-mini'
LOG_DIR = Path(__file__).resolve().parent.parent / 'data' / 'gpt'


class GPTError(Exception):
    pass


def calls_today(tag, day=None, log_dir=LOG_DIR):
    p = log_dir / f'{day or datetime.now():%Y%m%d}.jsonl'
    if not p.exists():
        return 0
    return sum(1 for line in p.read_text(encoding='utf-8').splitlines() if f'"tag": "{tag}"' in line)


def ask(system, user, schema, name, tag, limit, extra=None, timeout=120, log_dir=LOG_DIR):
    """답(dict). tag별 오늘 호출이 limit 이상이면 GPTError (돈이 나가므로 묻기 전에 막는다).
    물을 때마다 질문·답·토큰 수를 기록한다. extra는 기록에만 남기는 값 (종목 코드 등)"""
    key = os.getenv('OPENAI_API_KEY', '').strip()
    if not key:
        raise GPTError('.env에 OPENAI_API_KEY가 없습니다')
    if calls_today(tag, log_dir=log_dir) >= limit:
        raise GPTError(f'오늘 {tag} GPT 호출 상한 {limit}회에 닿음')
    model = os.getenv('OPENAI_MODEL', '').strip() or DEFAULT_MODEL
    body = {'model': model,
            'messages': [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}],
            'response_format': {'type': 'json_schema', 'json_schema': {'name': name, 'strict': True, 'schema': schema}}}
    started = time.time()
    try:
        res = requests.post(API_URL, json=body, timeout=timeout, headers={'Authorization': f'Bearer {key}'})
    except requests.RequestException as ex:
        raise GPTError(f'연결 오류: {ex}') from None
    answer, err = None, None
    if res.status_code == 200:
        out = res.json()
        msg = out['choices'][0]['message']
        if msg.get('refusal'):
            err = f"거절: {msg['refusal']}"
        else:
            answer = json.loads(msg['content'])
        usage = out.get('usage') or {}
    else:
        err, usage = f'HTTP {res.status_code}: {res.text[:200]}', {}
    log_dir.mkdir(parents=True, exist_ok=True)
    rec = {'time': datetime.now().strftime('%Y-%m-%d %H:%M:%S'), 'tag': tag, 'model': model,
           'seconds': round(time.time() - started, 1), 'usage': usage, 'extra': extra or {},
           'user': user, 'answer': answer, 'error': err}
    with open(log_dir / f'{datetime.now():%Y%m%d}.jsonl', 'a', encoding='utf-8') as f:
        f.write(json.dumps(rec, ensure_ascii=False) + '\n')
    if err:
        raise GPTError(err)
    return answer
