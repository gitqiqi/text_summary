"""标准库 OpenAI 兼容客户端；不依赖服务端 vLLM 环境。"""
import argparse
import json
import os
import time
from datetime import datetime
from zoneinfo import ZoneInfo
from urllib.request import Request, urlopen


class OutputLengthError(ValueError):
    """输出被服务端截断，不能作为完整JSON保存。"""


def request(path, payload=None):
    base = os.getenv('LLM_BASE_URL', 'http://127.0.0.1:18000/v1').rstrip('/')
    headers = {'Content-Type': 'application/json'}
    key = os.getenv('LLM_API_KEY')
    if key:
        headers['Authorization'] = f'Bearer {key}'
    req = Request(base + path, headers=headers,
                  data=None if payload is None else json.dumps(payload).encode())
    with urlopen(req, timeout=300) as response:
        return json.load(response)


def chat(text, *, json_mode=False, metadata=None, schema=None, max_tokens=None):
    max_tokens = int(os.getenv('LLM_MAX_TOKENS', '6144')) if max_tokens is None else int(max_tokens)
    if max_tokens <= 0:
        raise ValueError('LLM_MAX_TOKENS 必须为正整数')
    payload = {
        'model': os.getenv('LLM_MODEL', 'qwen3-8b'),
        'messages': [{'role': 'user', 'content': text}],
        'max_tokens': max_tokens, 'temperature': 0.2,
        'chat_template_kwargs': {'enable_thinking': False},
    }
    if schema is not None:
        payload['response_format'] = {'type': 'json_schema', 'json_schema': {
            'name': 'education_summary', 'schema': schema}}
    elif json_mode:
        payload['response_format'] = {'type': 'json_object'}
    meta = metadata if metadata is not None else {}
    meta['started_at'] = datetime.now(ZoneInfo('Asia/Shanghai')).replace(tzinfo=None)
    # 完整 schema 仅发送给推理服务，不在每条运行记录中重复保存。
    params = {k: v for k, v in payload.items() if k not in ('messages', 'response_format')}
    if 'response_format' in payload:
        params['response_format'] = {'type': payload['response_format']['type']}
    meta['request_params_json'] = json.dumps(params, ensure_ascii=False)
    started = time.monotonic()
    try:
        result = request('/chat/completions', payload)
    finally:
        meta['finished_at'] = datetime.now(ZoneInfo('Asia/Shanghai')).replace(tzinfo=None)
        meta['duration_ms'] = int((time.monotonic() - started) * 1000)
    usage = result.get('usage') or {}
    meta.update(api_request_id=result.get('id'), response_model=result.get('model'),
                usage_json=json.dumps(usage) if usage else None)
    for key in ('prompt_tokens', 'completion_tokens', 'total_tokens'):
        meta[key] = usage.get(key)
    meta['cached_tokens'] = (usage.get('prompt_tokens_details') or {}).get('cached_tokens')

    choice = result['choices'][0]
    meta['finish_reason'] = choice['finish_reason']
    if choice['finish_reason'] != 'stop':
        if choice['finish_reason'] == 'length':
            raise OutputLengthError(f'输出达到长度上限，JSON 可能不完整，未保存；'
                             f'本次 max_tokens={max_tokens}，completion_tokens={meta["completion_tokens"]}。'
                             '可提高 LLM_MAX_TOKENS（须与输入合计不超过模型上下文上限），或缩小会话范围')
        raise ValueError(f"响应未正常完成：{choice['finish_reason']}")
    return choice['message']['content']


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='检查 API 和模型列表')
    parser.add_argument('prompt', nargs='?', default='请用一句中文介绍你能做什么。')
    args = parser.parse_args()
    print(json.dumps(request('/models'), ensure_ascii=False, indent=2)
          if args.check else chat(args.prompt))
