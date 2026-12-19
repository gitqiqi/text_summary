"""标准库 OpenAI 兼容客户端；不依赖服务端 vLLM 环境。"""
import argparse
import json
import os
from urllib.request import Request, urlopen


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


def chat(text, *, json_mode=False):
    payload = {
        'model': os.getenv('LLM_MODEL', 'qwen3-8b'),
        'messages': [{'role': 'user', 'content': text}],
        'max_tokens': 4096, 'temperature': 0.2,
        'chat_template_kwargs': {'enable_thinking': False},
    }
    if json_mode:
        payload['response_format'] = {'type': 'json_object'}
    result = request('/chat/completions', payload)
    choice = result['choices'][0]
    if choice['finish_reason'] != 'stop':
        raise ValueError(f"响应未正常完成：{choice['finish_reason']}")
    return choice['message']['content']


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='检查 API 和模型列表')
    parser.add_argument('prompt', nargs='?', default='请用一句中文介绍你能做什么。')
    args = parser.parse_args()
    print(json.dumps(request('/models'), ensure_ascii=False, indent=2)
          if args.check else chat(args.prompt))
