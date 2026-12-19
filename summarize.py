"""通过本地 Qwen 服务总结 UTF-8 文本。"""
import argparse
import json
import sys
from pathlib import Path

from client import chat


def summarize(text):
    if not text.strip():
        raise ValueError('文本为空')
    if len(text) > 6000:
        raise ValueError('文本超过 6000 字，请按话题拆分后处理')
    prompt = (Path(__file__).parent / 'prompts' / 'education_summary_v2.txt').read_text(encoding='utf-8')
    result = json.loads(chat(prompt + '\n\n【本次转写原文】\n' + text, json_mode=True))
    validate_result(result, text)
    return result


SCENARIOS = {
    'course_intro', 'student_background', 'assessment_placement', 'schedule_teacher',
    'reschedule_transfer', 'trial_experience', 'attendance_reminder', 'leave_makeup_replay',
    'homework_tutoring', 'learning_feedback', 'materials', 'logistics_address',
    'account_technical', 'service_handoff', 'pricing_promotion', 'enrollment_payment',
    'renewal_storage', 'cancellation_refund', 'invoice', 'service_complaint',
    'contact_followup', 'competitor_comparison', 'other', 'insufficient_context',
}
STATES = {'mentioned', 'inquired', 'requested', 'proposed', 'agreed', 'processing',
          'completed', 'declined', 'cancelled', 'disputed', 'unknown'}


def validate_result(result, source):
    if not isinstance(result, dict) or not isinstance(result.get('summary'), str) or not result['summary'].strip():
        raise ValueError('缺少有效摘要')
    for key in ('scenarios', 'facts', 'action_items', 'quality_flags'):
        if not isinstance(result.get(key), list):
            raise ValueError(f'输出字段 {key} 必须是数组')
    if result.get('resolution') not in {'resolved', 'partially_resolved', 'unresolved', 'unknown', 'not_applicable'}:
        raise ValueError('无效解决状态')
    for key in ('scenarios', 'facts', 'action_items'):
        for item in result[key]:
            if not isinstance(item, dict):
                raise ValueError('列表项必须是对象')
            if key == 'scenarios' and (item.get('code') not in SCENARIOS or item.get('state') not in STATES):
                raise ValueError('无效场景或状态标签')
            evidence = item.get('evidence')
            if not isinstance(evidence, list) or not evidence:
                raise ValueError('关键项目缺少原文依据')
            for entry in evidence:
                quote = entry.get('quote') if isinstance(entry, dict) else None
                if not isinstance(quote, str) or not quote.strip() or quote not in source:
                    raise ValueError('证据引文不在原文中，拒绝保存')



if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path, help='UTF-8 文本文件')
    args = parser.parse_args()
    try:
        print(json.dumps(summarize(args.input.read_text(encoding='utf-8')), ensure_ascii=False, indent=2))
    except (OSError, ValueError, KeyError) as exc:
        print(f'总结失败：{exc}', file=sys.stderr)
        sys.exit(1)
