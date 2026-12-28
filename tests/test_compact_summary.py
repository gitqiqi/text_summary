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
