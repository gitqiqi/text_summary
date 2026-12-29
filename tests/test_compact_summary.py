import json
import unittest
from unittest.mock import patch

from compact_summary import hydrate, source_messages
from summarize import summarize


def result():
    return dict(summary='客户计划11点提交作业。', scenarios=[], facts=[], action_items=[],
                learning_tags=[], need_tags=[], service_tags=[], quality_flags=[], resolution='unknown',
                other_scene_description=None,
                purchase_intent=dict(level='unknown', scope='不明', reason=None, source_ids=[]))


class CompactTests(unittest.TestCase):
    timeline = '[message_id=123 time=2026-12-20T10:00:00+08:00 speaker=客户1 type=text]\n11点再提交'

    def test_sources_restored_from_input_not_generated_quote(self):
        data = result()
        data['action_items'] = [dict(action='提交作业', actor=None, nature='committed',
                                     due_text='11点', condition=None, source_ids=[123])]
        meta = {}
        with patch.dict('os.environ', {'SUMMARY_PIPELINE': 'compact'}), \
             patch('compact_summary.chat', return_value=json.dumps(data)) as model:
            output = summarize(self.timeline, msg_type='conversation',
                               speaker_sources={'客户1': '11点再提交'}, metadata=meta)
        model.assert_called_once()
        evidence = output['action_items'][0]['evidence'][0]
        self.assertEqual(evidence['quote'], '11点再提交')
        self.assertEqual(evidence['speaker'], '客户1')
        schema = model.call_args.kwargs['schema']
        self.assertNotIn('evidence', schema['properties']['action_items']['items']['properties'])
        self.assertEqual(schema['properties']['facts']['maxItems'], 0)
        self.assertEqual(json.loads(meta['request_params_json'])['pipeline'], 'compact')

    def test_unknown_source_never_invents_evidence(self):
        data = result()
        data['scenarios'] = [dict(code='homework_tutoring', source_ids=[999])]
        hydrate(data, source_messages(self.timeline))
        self.assertEqual(data['scenarios'][0]['evidence'], [])
        self.assertIn('invalid_source_message_id', data['quality_flags'])

    def test_question_answer_keeps_separate_speakers(self):
        timeline = self.timeline + '\n[message_id=124 time=2026-12-20T10:01:00+08:00 speaker=员工1 type=text]\n好的'
        data = result()
        data['scenarios'] = [dict(source_ids=[123, 124])]
        hydrate(data, source_messages(timeline))
        self.assertEqual([e['speaker'] for e in data['scenarios'][0]['evidence']], ['客户1', '员工1'])

    def test_truncation_retries_once_with_full_input_and_smaller_schema(self):
        from client import OutputLengthError
        calls = []
        def model(text, **kwargs):
            calls.append((text, kwargs))
            kwargs['metadata'].update(duration_ms=100, prompt_tokens=10, completion_tokens=20,
                total_tokens=30, cached_tokens=0, finish_reason='length' if len(calls)==1 else 'stop',
                request_params_json=json.dumps({'max_tokens':kwargs['max_tokens']}))
            if len(calls) == 1:
                raise OutputLengthError('truncated')
            return json.dumps(result())
        meta = {}
        with patch.dict('os.environ', {'SUMMARY_PIPELINE':'compact', 'LLM_MAX_TOKENS':'6144',
                                      'COMPACT_MAX_TOKENS':'2048', 'COMPACT_FALLBACK_MAX_TOKENS':'1024'}), \
             patch('compact_summary.chat', side_effect=model):
            output = summarize(self.timeline, msg_type='conversation', speaker_sources={'客户1':'11点再提交'}, metadata=meta)
        self.assertEqual(len(calls), 2)
        self.assertEqual([call[1]['max_tokens'] for call in calls], [2048, 1024])
        for text, kwargs in calls:
            self.assertIn('11点再提交', text)
            self.assertEqual(kwargs['schema']['properties']['summary']['maxLength'], 120 if kwargs['max_tokens']==2048 else 80)
        self.assertEqual(calls[1][1]['schema']['properties']['action_items']['maxItems'], 0)
        self.assertIn('output_scope_limited', output['quality_flags'])
        self.assertEqual(meta['total_tokens'], 60)
        self.assertEqual(meta['completion_tokens'], 40)
        self.assertTrue(json.loads(meta['request_params_json'])['fallback_used'])

    def test_second_truncation_stops_and_retains_both_attempts(self):
        from client import OutputLengthError
        def model(text, **kwargs):
            kwargs['metadata'].update(finish_reason='length', completion_tokens=kwargs['max_tokens'])
            raise OutputLengthError('truncated')
        meta = {}
        with patch.dict('os.environ', {'SUMMARY_PIPELINE':'compact'}), patch('compact_summary.chat', side_effect=model) as mocked:
            with self.assertRaises(OutputLengthError):
                summarize(self.timeline, msg_type='conversation', speaker_sources={'客户1':'11点再提交'}, metadata=meta)
        self.assertEqual(mocked.call_count, 2)
        self.assertEqual(meta['finish_reason'], 'length')
        self.assertEqual(len(json.loads(meta['usage_json'])['stages']), 2)

    def test_other_errors_do_not_trigger_length_retry(self):
        for error in (TimeoutError('timeout'), ValueError('invalid schema')):
            with self.subTest(error=type(error).__name__), \
                 patch.dict('os.environ', {'SUMMARY_PIPELINE':'compact'}), \
                 patch('compact_summary.chat', side_effect=error) as mocked:
                with self.assertRaises(type(error)):
                    summarize(self.timeline, msg_type='conversation', speaker_sources={'客户1':'11点再提交'})
                self.assertEqual(mocked.call_count, 1)
