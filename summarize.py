"""通过本地 Qwen 服务总结 UTF-8 文本。"""
import argparse
import json
import hashlib
import sys
from pathlib import Path

from client import chat


EVIDENCE_SCHEMA = {
    'type': 'object',
    'properties': {'quote': {'type': 'string', 'minLength': 1},
                   'speaker': {'type': 'string', 'minLength': 1},
                   'time_text': {'type': ['string','null']}},
    'required': ['quote','speaker','time_text'],
    'additionalProperties': False,
}
GROUNDED_ITEM_SCHEMA = {
    'type': 'object',
    'properties': {'evidence': {'type': 'array', 'minItems': 1, 'maxItems': 2, 'items': EVIDENCE_SCHEMA}},
    'required': ['evidence'],
    'additionalProperties': True,
}

OUTPUT_SCHEMA = {
    'type': 'object',
    'properties': {
        'summary': {'type': 'string'},
        **{key: {'type': 'array', 'items': GROUNDED_ITEM_SCHEMA} for key in
           ('scenarios', 'facts', 'action_items', 'learning_tags', 'need_tags', 'service_tags')},
        'quality_flags': {'type': 'array', 'items': {'type': 'string'}},
        'resolution': {'type': 'string', 'enum': ['resolved','partially_resolved','unresolved','unknown','not_applicable']},
        'other_scene_description': {'type': ['string','null']},
        'purchase_intent': {'type': 'object', 'properties': {
            'level': {'type': 'string', 'enum': ['explicit_enroll','considering','explicit_decline','unknown']},
            'scope': {'type': 'string', 'enum': ['本机构','其他机构','不明']},
            'reason': {'type': ['string','null']},
            'evidence': {'type': 'array', 'items': EVIDENCE_SCHEMA},
        }, 'required': ['level','scope','reason','evidence'], 'additionalProperties': False},
    },
    'required': ['summary','scenarios','facts','action_items','learning_tags','need_tags',
                 'service_tags','quality_flags','resolution','other_scene_description','purchase_intent'],
    'additionalProperties': False,
}

def summarize(text, *, msg_type="voice", left_text="", right_text="", metadata=None, speaker_sources=None, speaker_roles=None):
    if not text.strip():
        raise ValueError('文本为空')
    if len(text) > 6000:
        raise ValueError('文本超过 6000 字，请按话题拆分后处理')
    channels = {}
    if msg_type == 'meeting_voice_call':
        for label, value in [('左', left_text), ('右', right_text)]:
            if value and value.strip() not in ('单声道', '无', 'null'):
                channels[label] = value
    if speaker_sources is not None:
        channels = speaker_sources
        if not channels:
            raise ValueError('会话没有可总结的文字或语音转写')
    if not channels:
        channels = {'说话方': text}
    if sum(map(len, channels.values())) + len(text) > 14000:
        raise ValueError('声道与时间线总输入过长，请分段处理')
    context = {'msg_type': msg_type, 'speaker_sources': channels, 'timeline': text}
    if speaker_roles is not None:
        context['speaker_roles'] = speaker_roles
    prompt = (Path(__file__).parent / 'prompts' / 'education_summary_v2.txt').read_text(encoding='utf-8')
    if metadata is not None:
        metadata['prompt_hash'] = hashlib.sha256(prompt.encode()).hexdigest()
    result = json.loads(chat(prompt + '\n\n【本次结构化输入】\n' + json.dumps(context, ensure_ascii=False), json_mode=True, metadata=metadata, schema=OUTPUT_SCHEMA))
    validate_result(result, text, channels=channels)
    return result


LEARNING = {
 'background': {'grade','curriculum_version','prior_experience','school_performance'},
 'mastery': {'strength','weak_point','calculation','reading_reasoning','application'},
 'adaptation': {'too_difficult','too_easy','pace_mismatch','understood','not_understood','teacher_style'},
 'classroom': {'attendance','punctuality','participation','accuracy','attention_observation'},
 'after_class': {'homework_completion','submission','correction','preview','review','replay_completion'},
 'goal': {'foundation','enrichment','placement_upgrade','exam_preparation','interest'},
}
NEEDS = {'schedule_conflict','limited_time','price_budget','teacher_preference','class_level',
 'learning_support','parent_support','device_access','materials_delivery','course_format','health_schedule','other'}
SERVICES = {'callback','send_materials','assessment_followup','schedule_followup','tutoring_followup',
 'homework_followup','technical_support','logistics_followup','refund_followup','invoice_followup',
 'handoff','complaint_handling','other'}


SCENARIOS = {
    'course_intro', 'student_background', 'assessment_placement', 'schedule_teacher',
    'reschedule_transfer', 'trial_experience', 'attendance_reminder', 'leave_makeup_replay',
    'homework_tutoring', 'learning_feedback', 'materials', 'logistics_address',
    'account_technical', 'service_handoff', 'pricing_promotion', 'enrollment_payment',
    'renewal_storage', 'cancellation_refund', 'invoice', 'service_complaint',
    'contact_followup', 'competitor_comparison', 'health_constraint', 'decision_followup',
    'other', 'insufficient_context',
}
STATES = {'mentioned', 'inquired', 'requested', 'proposed', 'agreed', 'processing',
          'completed', 'declined', 'cancelled', 'disputed', 'unknown'}


# 在生成阶段限制枚举，避免模型自由编写场景代码和状态。
OUTPUT_SCHEMA['properties']['scenarios']['items'] = {
    **GROUNDED_ITEM_SCHEMA,
    'properties': {
        **GROUNDED_ITEM_SCHEMA['properties'],
        'code': {'type': 'string', 'enum': sorted(SCENARIOS)},
        'state': {'type': 'string', 'enum': sorted(STATES)},
    },
    'required': ['code', 'state', 'evidence'],
}


for _field, _categories in (('need_tags', NEEDS), ('service_tags', SERVICES)):
    _properties = {**GROUNDED_ITEM_SCHEMA['properties'],
                   'category': {'type': 'string', 'enum': sorted(_categories)}}
    _required = ['category', 'evidence']
    if _field == 'service_tags':
        _properties['state'] = {'type': 'string', 'enum': sorted(STATES)}
        _required.append('state')
    OUTPUT_SCHEMA['properties'][_field]['items'] = {
        **GROUNDED_ITEM_SCHEMA, 'properties': _properties, 'required': _required,
    }


# 在生成时直接约束事实类型、动作性质和学情配对，减少自由标签造成的混淆。
FACT_KINDS = {'background', 'need', 'constraint', 'response', 'policy', 'suggestion',
              'outcome', 'open_question'}
ACTION_NATURES = {'requested', 'agreed', 'committed', 'conditional'}
for _field, _property, _values in (('facts', 'kind', FACT_KINDS),
                                  ('action_items', 'nature', ACTION_NATURES)):
    OUTPUT_SCHEMA['properties'][_field]['items'] = {
        **GROUNDED_ITEM_SCHEMA,
        'properties': {**GROUNDED_ITEM_SCHEMA['properties'],
                       _property: {'type': 'string', 'enum': sorted(_values)}},
        'required': [_property, 'evidence'],
    }
OUTPUT_SCHEMA['properties']['learning_tags']['items'] = {
    **GROUNDED_ITEM_SCHEMA,
    'properties': {**GROUNDED_ITEM_SCHEMA['properties'],
                   'category': {'type': 'string', 'enum': sorted(LEARNING)},
                   'tag': {'type': 'string', 'enum': sorted(set().union(*LEARNING.values()))}},
    'required': ['category', 'tag', 'value', 'evidence'],
    'anyOf': [
        {'properties': {'category': {'const': category},
                        'tag': {'enum': sorted(tags)}}}
        for category, tags in LEARNING.items()
    ],
}


# 生成阶段限制条目数量，避免先生成大量重复内容再在客户端裁剪。
OUTPUT_LIMITS = {'scenarios': 4, 'facts': 4, 'action_items': 3,
                 'learning_tags': 6, 'need_tags': 4, 'service_tags': 3}
for _field, _limit in OUTPUT_LIMITS.items():
    OUTPUT_SCHEMA['properties'][_field]['maxItems'] = _limit
OUTPUT_SCHEMA['properties']['purchase_intent']['properties']['evidence']['maxItems'] = 2


def normalize_label(item, field, allowed, fallback, result, flag):
    value = item.get(field)
    if not isinstance(value, str) or value not in allowed:
        item['raw_' + field] = value
        item[field] = fallback
        if flag not in result['quality_flags']:
            result['quality_flags'].append(flag)


def validate_result(result, source, *, channels=None):
    if not isinstance(result, dict) or not isinstance(result.get('summary'), str) or not result['summary'].strip():
        raise ValueError('缺少有效摘要')
    for key in ('scenarios', 'facts', 'action_items', 'quality_flags', 'learning_tags', 'need_tags', 'service_tags'):
        if not isinstance(result.get(key), list):
            raise ValueError(f'输出字段 {key} 必须是数组')
    if result.get('resolution') not in {'resolved', 'partially_resolved', 'unresolved', 'unknown', 'not_applicable'}:
        raise ValueError('无效解决状态')
    intent = result.get('purchase_intent')
    if not isinstance(intent, dict) or intent.get('level') not in {'explicit_enroll','considering','explicit_decline','unknown'}:
        raise ValueError('缺少或无效购买意向')
    if intent.get('scope') not in {'本机构','其他机构','不明'}:
        raise ValueError('购买意向归属无效')
    for key in ('scenarios', 'facts', 'action_items', 'learning_tags', 'need_tags', 'service_tags', 'purchase_intent'):

        for index, item in enumerate([intent] if key == 'purchase_intent' else result[key]):
            if not isinstance(item, dict):
                raise ValueError('列表项必须是对象')
            if key == 'scenarios':
                normalize_label(item, 'code', SCENARIOS, 'other', result, 'invalid_scenario_label')
                normalize_label(item, 'state', STATES, 'unknown', result, 'invalid_scenario_label')
            if key == 'learning_tags':
                category, tag = item.get('category'), item.get('tag')
                if (not isinstance(category, str) or not isinstance(tag, str)
                        or tag not in LEARNING.get(category, set())):
                    item['raw_category'], item['raw_tag'] = category, tag
                    item['category'], item['tag'] = 'unknown', 'unknown'
                    if 'invalid_learning_label' not in result['quality_flags']:
                        result['quality_flags'].append('invalid_learning_label')
            if key == 'need_tags':
                normalize_label(item, 'category', NEEDS, 'other', result, 'invalid_need_label')
            if key == 'service_tags':
                normalize_label(item, 'category', SERVICES, 'other', result, 'invalid_service_label')
                normalize_label(item, 'state', STATES, 'unknown', result, 'invalid_service_label')
            evidence = item.get('evidence')
            if key == 'purchase_intent' and item['level'] == 'unknown' and evidence == []:
                continue
            if not isinstance(evidence, list) or not evidence:
                raise ValueError(f'{key}[{index}] 缺少原文依据；没有依据的项目应省略')
            for entry in evidence:
                quote = entry.get('quote') if isinstance(entry, dict) else None
                if not isinstance(quote, str) or not quote.strip():
                    raise ValueError('证据引文必须是非空文本')
                if channels is not None:
                    speaker = entry.get('speaker')
                    if speaker not in channels:
                        raise ValueError('模型编造或未明确证据声道，拒绝保存')
                    matched = quote in channels[speaker]
                else:
                    matched = quote in source
                entry['verification_status'] = 'verified' if matched else 'unverified'
                if not matched and 'unverified_evidence' not in result['quality_flags']:
                    result['quality_flags'].append('unverified_evidence')




if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path, help='UTF-8 文本文件')
    args = parser.parse_args()
    try:
        print(json.dumps(summarize(args.input.read_text(encoding='utf-8')), ensure_ascii=False, indent=2))
    except (OSError, ValueError, KeyError) as exc:
        print(f'总结失败：{exc}', file=sys.stderr)
        sys.exit(1)
