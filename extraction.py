"""先提取原文事实与明确动作，不在这一步选择业务标签。"""
import json
import re
from copy import deepcopy

from client import chat

EXTRACTION_SCHEMA = {
    'type': 'object',
    'properties': {
        'observations': {'type': 'array', 'maxItems': 12, 'items': {
            'type': 'object',
            'properties': {
                'kind': {'type': 'string', 'enum': [
                    'background', 'need', 'constraint', 'response', 'policy',
                    'suggestion', 'outcome', 'open_question']},
                'speaker': {'type': 'string'},
                'statement': {'type': 'string', 'minLength': 1},
                'quote': {'type': 'string', 'minLength': 1},
            },
            'required': ['kind', 'speaker', 'quote', 'statement'], 'additionalProperties': False,
        }},
        'actions': {'type': 'array', 'maxItems': 3, 'items': {
            'type': 'object',
            'properties': {
                'action': {'type': 'string', 'minLength': 1},
                'actor': {'type': ['string', 'null']},
                'due_text': {'type': ['string', 'null']},
                'condition': {'type': ['string', 'null']},
                'nature': {'type': 'string', 'enum': ['requested', 'agreed', 'committed', 'conditional']},
                'evidence': {'type': 'array', 'minItems': 1, 'maxItems': 2, 'items': {
                    'type': 'object', 'properties': {
                        'speaker': {'type': 'string'}, 'quote': {'type': 'string', 'minLength': 1},
                        'time_text': {'type': 'null'},
                    }, 'required': ['speaker', 'quote', 'time_text'], 'additionalProperties': False,
                }},
            },
            'required': ['action', 'actor', 'due_text', 'condition', 'nature', 'evidence'],
            'additionalProperties': False,
        }},
    },
    'required': ['observations', 'actions'], 'additionalProperties': False,
}


def extract(context, prompt, metadata):
    result = json.loads(chat(prompt + '\n\n【本次结构化输入】\n' + json.dumps(context, ensure_ascii=False),
                             schema=EXTRACTION_SCHEMA, metadata=metadata))
    if not isinstance(result, dict) or any(not isinstance(result.get(k), list) for k in ('observations', 'actions')):
        raise ValueError('事实提取结果缺少observations/actions数组')
    channels = context['speaker_sources']
    for observation in result['observations']:
        if not isinstance(observation, dict) or observation.get('kind') not in EXTRACTION_SCHEMA['properties']['observations']['items']['properties']['kind']['enum']:
            raise ValueError('事实提取项格式无效')
        check_evidence(observation, channels)
    for action in result['actions']:
        if not isinstance(action, dict) or not isinstance(action.get('evidence'), list) or not action['evidence']:
            raise ValueError('明确动作缺少证据')
        if action.get('nature') not in {'requested', 'agreed', 'committed', 'conditional'}:
            raise ValueError('明确动作性质无效')
        for evidence in action['evidence']:
            check_evidence(evidence, channels)
        # 相对期限只能来自这项动作的证据，不从邻近的开课日期推断。
        due = action.get('due_text')
        if due is not None and (not isinstance(due, str) or not due.strip()
                                or not any(due in e['quote'] for e in action['evidence'])):
            action['due_text'] = None
            action['deadline_status'] = 'unverified'
    return result


def check_evidence(evidence, channels):
    if not isinstance(evidence, dict) or not isinstance(evidence.get('quote'), str) or not evidence['quote'].strip():
        raise ValueError('事实提取证据必须是非空文本')
    if evidence.get('speaker') not in channels:
        raise ValueError('事实提取使用了未知说话方')
    # 不因引文逐字匹配失败阻断；后续校验和定位会标为unverified。


def classification_context(context, extracted):
    """第二步只看已提取内容，不重新扩写原始聊天。"""
    channels = {}
    for observation in extracted['observations']:
        channels.setdefault(observation['speaker'], []).append(observation['quote'])
    for action in extracted['actions']:
        for evidence in action['evidence']:
            channels.setdefault(evidence['speaker'], []).append(evidence['quote'])
    # 仅携带匹配到的原始消息位置，不把整段原文重复送入分类阶段。
    located = deepcopy(extracted)
    blocks = re.findall(r'\[message_id=(\d+) time=(\S+) speaker=(\S+) type=[^\]]+\]\n(.*?)(?=\n\[message_id=|\Z)',
                        context.get('timeline', ''), re.S)
    for observation in located['observations']:
        observation['source_positions'] = [
            {'message_id': int(mid), 'time': stamp, 'order': order}
            for order, (mid, stamp, speaker, body) in enumerate(blocks)
            if speaker == observation['speaker'] and observation['quote'] in body]
    return {
        'msg_type': context['msg_type'],
        'speaker_roles': context.get('speaker_roles', {}),
        'speaker_sources': {k: '\n'.join(dict.fromkeys(v)) for k, v in channels.items()},
        'extracted': located,
    }


def authoritative_facts(extracted):
    # 只保留原话与归属，不在分类阶段把“不会多扣”改成“不扣”。
    return [{'kind': observation['kind'],
             'statement': observation.get('statement') or observation['quote'],
             'evidence': [{'quote': observation['quote'], 'speaker': observation['speaker'], 'time_text': None}]}
            for observation in extracted['observations'][:4]]


def classification_schema(output_schema):
    schema = deepcopy(output_schema)
    # 分类阶段无权重新创造事实和待办，最终由提取阶段填充。
    for field in ('facts', 'action_items'):
        schema['properties'][field]['maxItems'] = 0
    return schema
