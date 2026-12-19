import unittest
from summarize import validate_result

class SummaryTests(unittest.TestCase):
    def result(self, quote):
        return {'summary':'咨询上午排课', 'scenarios':[{'code':'schedule_teacher',
                'state':'inquired','evidence':[{'quote':quote}]}],
                'learning_tags':[], 'need_tags':[], 'service_tags':[],
                'purchase_intent':{'level':'unknown','scope':'不明','evidence':[]},
                'facts':[], 'action_items':[], 'quality_flags':[], 'resolution':'unknown'}

    def test_real_quote(self):
        validate_result(self.result('上午能上吗'), '老师，上午能上吗？')

    def test_unmatched_quote_is_flagged(self):
        result = self.result('已经安排好了')
        validate_result(result, '上午能上吗？')
        self.assertIn('unverified_evidence', result['quality_flags'])
        self.assertEqual(result['scenarios'][0]['evidence'][0]['verification_status'], 'unverified')

    def test_unknown_label_preserved_and_normalized(self):
        result=self.result('上午能上吗')
        result['scenarios'][0]['state']='成交'
        result['scenarios'][0]['code'] = '模型自定义场景'
        validate_result(result, '上午能上吗？')
        item = result['scenarios'][0]
        self.assertEqual(item['code'], 'other')
        self.assertEqual(item['state'], 'unknown')
        self.assertEqual(item['raw_state'], '成交')
        self.assertEqual(item['raw_code'], '模型自定义场景')
        self.assertIn('invalid_scenario_label', result['quality_flags'])

    def test_voice_cannot_invent_channel(self):
        result=self.result('上午能上吗')
        result['scenarios'][0]['evidence'][0]['speaker']='右'
        with self.assertRaises(ValueError):
            validate_result(result, '上午能上吗？', channels={'说话方':'上午能上吗？'})

    def test_quote_must_belong_to_channel(self):
        result=self.result('上午能上吗')
        result['scenarios'][0]['evidence'][0]['speaker']='右'
        validate_result(result, '上午能上吗？可以。', channels={'左':'上午能上吗？','右':'可以。'})
        self.assertEqual(result['scenarios'][0]['evidence'][0]['verification_status'], 'unverified')


    def test_unsubstantiated_intent_becomes_unknown(self):
        result=self.result('上午能上吗')
        result['purchase_intent']['level']='explicit_enroll'
        validate_result(result, '上午能上吗？')
        self.assertEqual(result['purchase_intent']['level'], 'unknown')
        self.assertIn('omitted_ungrounded_items', result['quality_flags'])

    def test_learning_category_must_match(self):
        result=self.result('上午能上吗')
        result['learning_tags']=[{'category':'background','tag':'too_difficult', 'evidence':[{'quote':'上午能上吗'}]}]
        validate_result(result, '上午能上吗？')
        self.assertEqual(result['learning_tags'][0]['tag'], 'unknown')
        self.assertEqual(result['learning_tags'][0]['raw_tag'], 'too_difficult')
        self.assertIn('invalid_learning_label', result['quality_flags'])

    def test_missing_evidence_omits_item_without_stopping(self):
        result=self.result('上午能上吗')
        result['facts']=[{'kind':'need','statement':'测试'}]
        validate_result(result,'上午能上吗？')
        self.assertEqual(result['facts'], [])
        self.assertEqual(len(result['scenarios']), 1)
        self.assertIn('omitted_ungrounded_items', result['quality_flags'])

    def test_schema_requires_evidence_for_each_label(self):
        from summarize import OUTPUT_SCHEMA
        for field in ('scenarios','facts','action_items','learning_tags','need_tags','service_tags'):
            item=OUTPUT_SCHEMA['properties'][field]['items']
            self.assertIn('evidence',item['required'])
            self.assertEqual(item['properties']['evidence']['minItems'],1)

    def test_scenario_schema_limits_codes_and_states(self):
        from summarize import OUTPUT_SCHEMA, SCENARIOS, STATES
        item = OUTPUT_SCHEMA['properties']['scenarios']['items']
        self.assertEqual(set(item['properties']['code']['enum']), SCENARIOS)
        self.assertEqual(set(item['properties']['state']['enum']), STATES)
        self.assertIn('code', item['required'])
        self.assertIn('state', item['required'])

    def test_invalid_need_and_service_labels_do_not_abort(self):
        result = self.result('上午能上吗')
        result['need_tags'] = [{'category': '课程咨询', 'evidence': [{'quote': '上午能上吗'}]}]
        result['service_tags'] = [{'category': '自定义服务', 'state': '正在跟进', 'evidence': [{'quote': '上午能上吗'}]}]
        validate_result(result, '上午能上吗？')
        self.assertEqual(result['need_tags'][0]['category'], 'other')
        self.assertEqual(result['need_tags'][0]['raw_category'], '课程咨询')
        self.assertEqual(result['service_tags'][0]['category'], 'other')
        self.assertEqual(result['service_tags'][0]['state'], 'unknown')
        self.assertIn('invalid_need_label', result['quality_flags'])
        self.assertIn('invalid_service_label', result['quality_flags'])

    def test_need_and_service_schema_constrains_categories(self):
        from summarize import OUTPUT_SCHEMA, NEEDS, SERVICES
        for field, allowed in [('need_tags', NEEDS), ('service_tags', SERVICES)]:
            item = OUTPUT_SCHEMA['properties'][field]['items']
            self.assertEqual(set(item['properties']['category']['enum']), allowed)
            self.assertIn('category', item['required'])

    def test_compact_output_limits_apply_during_generation(self):
        from summarize import OUTPUT_SCHEMA, OUTPUT_LIMITS
        for field, limit in OUTPUT_LIMITS.items():
            schema = OUTPUT_SCHEMA['properties'][field]
            self.assertEqual(schema['maxItems'], limit)
            self.assertEqual(schema['items']['properties']['evidence']['maxItems'], 2)

    def test_database_roles_are_included_in_model_input(self):
        import json
        from unittest.mock import patch
        from summarize import summarize
        result = self.result('上午能上吗')
        result['scenarios'][0]['evidence'][0]['speaker'] = '客户1'
        roles = {'客户1': '客户', '员工1': '员工'}
        extracted = {'observations': [{'kind': 'need', 'speaker': '客户1', 'quote': '上午能上吗'}], 'actions': []}
        with patch('extraction.chat', return_value=json.dumps(extracted)), patch('summarize.chat', return_value=json.dumps(result)) as call:
            summarize('上午能上吗', msg_type='conversation',
                      speaker_sources={'客户1': '上午能上吗'}, speaker_roles=roles)
        context = json.loads(call.call_args.args[0].split('【本次结构化输入】\n', 1)[1])
        self.assertEqual(context['speaker_roles'], roles)

    def test_ungrounded_learning_tag_does_not_discard_grounded_tag(self):
        for missing in (None, [], {}, '无', [{'quote': ''}], [{'quote': None}], [None]):
            with self.subTest(missing=missing):
                result = self.result('上午能上吗')
                result['learning_tags'] = [
                    {'category': 'background', 'tag': 'grade', 'evidence': missing},
                    {'category': 'background', 'tag': 'curriculum_version',
                     'evidence': [{'quote': '北师大版'}]},
                ]
                validate_result(result, '上午能上吗？北师大版')
                self.assertEqual(len(result['learning_tags']), 1)
                self.assertEqual(result['learning_tags'][0]['tag'], 'curriculum_version')

    def test_empty_evidence_entry_is_dropped_but_real_evidence_is_kept(self):
        result = self.result('上午能上吗')
        result['scenarios'][0]['evidence'].append({'quote': ''})
        validate_result(result, '上午能上吗？')
        self.assertEqual(len(result['scenarios'][0]['evidence']), 1)
