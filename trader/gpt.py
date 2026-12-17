"""GPT 한 번 묻기 (OpenAI Chat Completions, JSON 스키마로 답 형식 고정) + 하루 호출 상한 + 기록

.env: OPENAI_API_KEY, OPENAI_MODEL (없으면 gpt-5-mini). 키는 로그·기록에 남기지 않는다.
GEMINI_API_KEY가 있으면 GEMINI_TAGS(급등주)만 Gemini로 묻는다 (GEMINI_MODEL, 없으면 gemini-3.5-flash-lite).
  무료 사용분은 구글이 내용을 서비스 개선에 쓸 수 있어, 팀원 매매·메모가 들어가는 복기·설명(review, explain)은 보내지 않는다.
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
GEMINI_URL = 'https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent'
GEMINI_MODEL = 'gemini-3.5-flash-lite'   # 12-18부터. 3.8-flash는 무료 하루 20회·자주 90초 초과, Lite는 하루 500회·2 ~ 8초 (12-17 비교)
GEMINI_MAX_TOKENS = 2048     # 생각 + 답 합계 상한. 정상 답은 700 안팎, 답을 끝내지 못하고 계속 쓰면 여기서 끊김 (12-17 지니언스 90초 초과)
GEMINI_TAGS = {'surge'}      # 종목·가격·뉴스 제목만 보내는 것. 팀원 자료가 들어가는 tag는 넣지 말 것
LOG_DIR = Path(__file__).resolve().parent.parent / 'data' / 'gpt'
RETRY_STATUS = {429, 500, 502, 503, 504}
RETRY_WAITS = (3, 8)         # 초. 최대 3번 묻고, 그래도 실패면 GPTError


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
    gemini = os.getenv('GEMINI_API_KEY', '').strip() if tag in GEMINI_TAGS else ''
    key = gemini or os.getenv('OPENAI_API_KEY', '').strip()
    if not key:
        raise GPTError('.env에 OPENAI_API_KEY가 없습니다')
    if calls_today(tag, log_dir=log_dir) >= limit:
        raise GPTError(f'오늘 {tag} GPT 호출 상한 {limit}회에 닿음')
    if gemini:
        model = os.getenv('GEMINI_MODEL', '').strip() or GEMINI_MODEL
        url, head = GEMINI_URL.format(model), {'x-goog-api-key': key}     # 키를 URL에 넣지 않음 (오류 문구에 찍힐 수 있어서)
        body = {'systemInstruction': {'parts': [{'text': system}]},
                'contents': [{'role': 'user', 'parts': [{'text': user}]}],
                'generationConfig': {'responseMimeType': 'application/json', 'responseJsonSchema': schema,
                                     'maxOutputTokens': GEMINI_MAX_TOKENS}}
    else:
        model = os.getenv('OPENAI_MODEL', '').strip() or DEFAULT_MODEL
        url, head = API_URL, {'Authorization': f'Bearer {key}'}
        body = {'model': model,
                'messages': [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}],
                'response_format': {'type': 'json_schema', 'json_schema': {'name': name, 'strict': True, 'schema': schema}}}
    started = time.time()
    for wait in RETRY_WAITS + (None,):                  # 서버 과부하(503 등)는 잠깐 뒤 다시. 기록·상한은 한 번으로 셈
        try:
            res = requests.post(url, json=body, timeout=timeout, headers=head)
        except requests.RequestException as ex:
            res = ex
            break
        if res.status_code not in RETRY_STATUS or wait is None:
            break
        time.sleep(wait)
    answer, err, usage = None, None, {}
    if isinstance(res, requests.RequestException):     # 시간 초과 등도 기록에 남김 (상한에도 한 번으로 셈)
        err = f'연결 오류: {res}'
    elif res.status_code == 200 and gemini:
        out = res.json()
        cand = (out.get('candidates') or [{}])[0]
        parts = (cand.get('content') or {}).get('parts') or []
        text = ''.join(p.get('text', '') for p in parts if not p.get('thought'))
        try:
            answer = json.loads(text)
        except ValueError:
            err = f"답을 못 읽음 ({cand.get('finishReason') or out.get('promptFeedback')}): {text[:100]}"
        usage = out.get('usageMetadata') or {}
    elif res.status_code == 200:
        out = res.json()
        msg = out['choices'][0]['message']
        if msg.get('refusal'):
            err = f"거절: {msg['refusal']}"
        else:
            answer = json.loads(msg['content'])
        usage = out.get('usage') or {}
    else:
        err = f'HTTP {res.status_code}: {res.text[:200]}'
    log_dir.mkdir(parents=True, exist_ok=True)
    rec = {'time': datetime.now().strftime('%Y-%m-%d %H:%M:%S'), 'tag': tag, 'model': model,
           'seconds': round(time.time() - started, 1), 'usage': usage, 'extra': extra or {},
           'user': user, 'answer': answer, 'error': err}
    with open(log_dir / f'{datetime.now():%Y%m%d}.jsonl', 'a', encoding='utf-8') as f:
        f.write(json.dumps(rec, ensure_ascii=False) + '\n')
    if err:
        raise GPTError(err)
    return answer
