import json
import unittest
from unittest.mock import patch

from extraction import extract, classification_context
from summarize import summarize, combine_stage_metadata, compact_result


def empty_result():
    return {'summary': '员工说明退款政策，客户准备继续观察。',
            'scenarios': [], 'facts': [], 'action_items': [], 'learning_tags': [],
            'need_tags': [], 'service_tags': [], 'quality_flags': [],
            'resolution': 'unknown', 'other_scene_description': None,
            'purchase_intent': {'level': 'unknown', 'scope': '不明', 'reason': None, 'evidence': []}}


class TwoStageTests(unittest.TestCase):
    def test_single_schema_requires_action_and_disallows_extra_fields(self):
        from summarize import single_schema
        schema = single_schema()
        for field in ('facts', 'action_items', 'learning_tags', 'service_tags'):
            self.assertFalse(schema['properties'][field]['items']['additionalProperties'])
        self.assertIn('action', schema['properties']['action_items']['items']['required'])

    def test_single_actions_drop_completed_and_clear_invented_deadline(self):
        from summarize import sanitize_single_actions
        result = {'action_items': [
            {'action': '申请优惠券', 'evidence': [{'quote': '我给您申请了一个'}]},
            {'action': '找题', 'due_text': '后天', 'evidence': [{'quote': '我明天找找'}]},
            {'action': '讲题', 'due_text': '明天上午', 'evidence': [{'quote': '明天上午帮我讲解'}]},
            {'evidence': [{'quote': '看看'}]}]}
        sanitize_single_actions(result)
        self.assertEqual(len(result['action_items']), 2)
        self.assertIsNone(result['action_items'][0]['due_text'])
        self.assertEqual(result['action_items'][1]['due_text'], '明天上午')

    def test_single_pipeline_calls_model_once_without_duplicate_input(self):
        with patch.dict('os.environ', {'SUMMARY_PIPELINE': 'single'}), \
             patch('extraction.chat') as extraction_call, \
             patch('summarize.chat', return_value=json.dumps(empty_result())) as model_call:
            summarize('唯一原始时间线', msg_type='conversation',
                      speaker_sources={'客户1': '不应重复发送的声道文本'})
        extraction_call.assert_not_called()
        model_call.assert_called_once()
        payload = model_call.call_args.args[0]
        self.assertEqual(payload.count('唯一原始时间线'), 1)
        self.assertNotIn('不应重复发送的声道文本', payload)

    def test_duplicate_scenes_merge_without_losing_sources(self):
        result = empty_result()
        first = {'quote': '正确率偏低', 'speaker': '客户1', 'time_text': None}
        second = {'quote': '正确率不到80%', 'speaker': '员工1', 'time_text': None}
        result['scenarios'] = [
            {'code': 'learning_feedback', 'state': 'mentioned', 'scope': '本机构', 'evidence': [first]},
            {'code': 'learning_feedback', 'state': 'mentioned', 'scope': '本机构', 'evidence': [first, second]},
            {'code': 'learning_feedback', 'state': 'inquired', 'scope': '本机构', 'evidence': [first]}]
        compact_result(result)
        self.assertEqual(len(result['scenarios']), 2)
        self.assertEqual(result['scenarios'][0]['evidence'], [first, second])

    def test_classifier_receives_actual_message_positions(self):
        context = self.context()
        context['timeline'] = ('[message_id=1 time=2026-12-20T04:37:06+00:00 speaker=员工1 type=text]\n'
                               '如果不行可以退，不会多扣课时。\n'
                               '[message_id=2 time=2026-12-20T05:02:06+00:00 speaker=客户1 type=text]\n'
                               '眼睛没好，再观察几天。')
        extracted = self.extracted()
        located = classification_context(context, extracted)['extracted']['observations'][0]
        self.assertEqual(located['source_positions'][0]['message_id'], 1)
        self.assertEqual(located['source_positions'][0]['order'], 0)
        self.assertNotIn('source_positions', extracted['observations'][0])

    def test_concise_statement_preserves_original_evidence(self):
        from extraction import authoritative_facts
        extracted = self.extracted()
        extracted['observations'][0]['statement'] = '若不行可退，不会多扣课时'
        fact = authoritative_facts(extracted)[0]
        self.assertEqual(fact['statement'], '若不行可退，不会多扣课时')
        self.assertEqual(fact['evidence'][0]['quote'], extracted['observations'][0]['quote'])

    def context(self):
        return {'msg_type': 'conversation', 'speaker_sources': {
            '员工1': '如果不行可以退，不会多扣课时。离开课还有两周，再看看情况。',
            '客户1': '眼睛没好，再观察几天。'},
            'timeline': '原始消息时间线', 'speaker_roles': {'员工1': '员工', '客户1': '客户'}}

    def extracted(self):
        return {'observations': [{'kind': 'policy', 'speaker': '员工1',
                                  'quote': '如果不行可以退，不会多扣课时。'}], 'actions': []}

    def test_second_stage_cannot_create_action_or_rewrite_policy_fact(self):
        output = empty_result()
        output['facts'] = [{'kind': 'policy', 'statement': '不扣课时'}]
        output['action_items'] = [{'action': '观察两周', 'actor': '员工1', 'due_text': '两周后'}]
        context = self.context()
        with patch('extraction.chat', return_value=json.dumps(self.extracted())), \
             patch('summarize.chat', return_value=json.dumps(output)) as classify:
            result = summarize('原始消息时间线', msg_type='conversation',
                               speaker_sources=context['speaker_sources'], speaker_roles=context['speaker_roles'])
        self.assertEqual(result['action_items'], [])
        self.assertIn('不会多扣课时', result['facts'][0]['statement'])
        self.assertNotEqual(result['facts'][0]['statement'], '不扣课时')
        self.assertEqual(classify.call_args.kwargs['schema']['properties']['action_items']['maxItems'], 0)
        self.assertEqual(classify.call_args.kwargs['schema']['properties']['facts']['maxItems'], 0)

    def test_extraction_empty_means_empty_tags_not_forced_classification(self):
        with patch('extraction.chat', return_value='{"observations": [], "actions": []}'), \
             patch('summarize.chat') as classify:
            result = summarize('好的', msg_type='conversation', speaker_sources={'客户1': '好的'})
        classify.assert_not_called()
        for field in ('scenarios', 'facts', 'action_items', 'learning_tags', 'need_tags', 'service_tags'):
            self.assertEqual(result[field], [])

    def test_second_stage_does_not_receive_unextracted_raw_text(self):
        classified = classification_context(self.context(), self.extracted())
        self.assertNotIn('timeline', classified)
        self.assertNotIn('两周', json.dumps(classified, ensure_ascii=False))
        self.assertEqual(classified['speaker_roles']['员工1'], '员工')

    def test_deadline_not_in_action_evidence_is_left_empty(self):
        extracted = self.extracted()
        extracted['actions'] = [{'action': '观察', 'actor': None, 'due_text': '两周后',
                                 'condition': None, 'nature': 'requested',
                                 'evidence': [{'speaker': '员工1', 'quote': '再看看情况。', 'time_text': None}]}]
        with patch('extraction.chat', return_value=json.dumps(extracted)):
            result = extract(self.context(), '提取', {})
        self.assertIsNone(result['actions'][0]['due_text'])
        self.assertEqual(result['actions'][0]['deadline_status'], 'unverified')

    def test_explicit_tomorrow_deadline_is_preserved(self):
        extracted = {'observations': [], 'actions': [{'action': '完成测试', 'actor': None,
            'due_text': '明天', 'condition': None, 'nature': 'agreed',
            'evidence': [{'speaker': '客户1', 'quote': '明天先测试吧', 'time_text': None}]}]}
        with patch('extraction.chat', return_value=json.dumps(extracted)):
            result = extract({'speaker_sources': {'客户1': '明天先测试吧'}}, '提取', {})
        self.assertEqual(result['actions'][0]['due_text'], '明天')

    def test_usage_counts_both_requests_and_retains_request_ids(self):
        first = {'prompt_tokens': 100, 'completion_tokens': 20, 'total_tokens': 120,
                 'cached_tokens': None, 'api_request_id': 'extract-id', 'response_model': 'model',
                 'request_params_json': '{"model":"model"}', 'finish_reason': 'stop'}
        second = dict(first, prompt_tokens=50, completion_tokens=10, total_tokens=60,
                      api_request_id='classify-id')
        meta = {}
        combine_stage_metadata(meta, [('extract', first), ('classify', second)], 1234)
        self.assertEqual(meta['total_tokens'], 180)
        self.assertEqual(meta['duration_ms'], 1234)
        self.assertIsNone(meta['cached_tokens'])
        stages = json.loads(meta['usage_json'])['stages']
        self.assertEqual([s['api_request_id'] for s in stages], ['extract-id', 'classify-id'])
        self.assertNotIn('schema', meta['request_params_json'])

    def test_missing_usage_is_not_counted_as_zero(self):
        meta = {}
        combine_stage_metadata(meta, [('extract', {'total_tokens': 100}), ('classify', {})], 100)
        self.assertIsNone(meta['total_tokens'])

    def test_failed_first_stage_does_not_call_classifier(self):
        meta = {}
        with patch('extraction.chat', side_effect=TimeoutError), patch('summarize.chat') as classify:
            with self.assertRaises(TimeoutError):
                summarize('好的', msg_type='conversation', speaker_sources={'客户1': '好的'}, metadata=meta)
        classify.assert_not_called()
        self.assertIsNone(meta['total_tokens'])
        self.assertIn('duration_ms', meta)
