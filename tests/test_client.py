import io
import json
import unittest
from unittest.mock import patch

import client


class ClientTests(unittest.TestCase):
    @patch.dict('os.environ', {'LLM_API_KEY': 'test-key'}, clear=True)
    def test_request_and_thinking_disabled(self):
        response = {'choices': [{'finish_reason': 'stop', 'message': {'content': '摘要'}}]}
        with patch('client.urlopen', return_value=io.BytesIO(json.dumps(response).encode())) as send:
            self.assertEqual(client.chat('测试'), '摘要')
        req = send.call_args.args[0]
        self.assertEqual(req.full_url, 'http://127.0.0.1:18000/v1/chat/completions')
        self.assertEqual(req.get_header('Authorization'), 'Bearer test-key')
        self.assertFalse(json.loads(req.data)['chat_template_kwargs']['enable_thinking'])

    def test_truncated_response_is_not_accepted(self):
        response = {'choices': [{'finish_reason': 'length', 'message': {'content': '不完整'}}]}
        with patch('client.request', return_value=response):
            with self.assertRaises(ValueError):
                client.chat('测试')

    def test_usage_retained_when_output_truncated(self):
        response = {'id':'req-1','model':'qwen3-8b','usage':{'prompt_tokens':20,
                    'completion_tokens':10,'total_tokens':30},
                    'choices':[{'finish_reason':'length','message':{'content':'partial'}}]}
        meta={}
        with patch('client.request',return_value=response):
            with self.assertRaises(ValueError):
                client.chat('测试',metadata=meta)
        self.assertEqual(meta['total_tokens'],30)
        self.assertIsNone(meta['cached_tokens'])
        self.assertEqual(meta['finish_reason'],'length')
        self.assertIn('finished_at',meta)

    def test_network_failure_has_timing_but_no_fake_usage(self):
        meta={}
        with patch('client.request',side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                client.chat('测试',metadata=meta)
        self.assertIn('duration_ms',meta)
        self.assertNotIn('total_tokens',meta)

    def test_schema_sent_to_server(self):
        response={'choices':[{'finish_reason':'stop','message':{'content':'{}'}}]}
        schema={'type':'object','required':['learning_tags']}
        with patch('client.request',return_value=response) as send:
            meta = {}
            client.chat('测试',schema=schema,metadata=meta)
        self.assertEqual(send.call_args.args[1]['response_format']['json_schema']['schema'],schema)

    def test_recorded_parameters_omit_schema_and_message(self):
        response = {'choices': [{'finish_reason': 'stop', 'message': {'content': '{}'}}]}
        schema = {'type': 'object', 'properties': {'private_field': {'type': 'string'}}}
        meta = {}
        with patch('client.request', return_value=response) as send:
            client.chat('不应存入运行参数的原文', schema=schema, metadata=meta)
        self.assertEqual(send.call_args.args[1]['response_format']['json_schema']['schema'], schema)
        params = json.loads(meta['request_params_json'])
        self.assertEqual(params['response_format'], {'type': 'json_schema'})
        self.assertEqual(params['max_tokens'], 6144)
        self.assertEqual(params['temperature'], 0.2)
        self.assertNotIn('messages', params)
        self.assertNotIn('private_field', meta['request_params_json'])

    @patch.dict('os.environ', {'LLM_MAX_TOKENS': '8192'})
    def test_configurable_output_budget(self):
        response = {'choices': [{'finish_reason': 'stop', 'message': {'content': '{}'}}]}
        with patch('client.request', return_value=response) as send:
            client.chat('测试')
        self.assertEqual(send.call_args.args[1]['max_tokens'], 8192)

    @patch.dict('os.environ', {'LLM_MAX_TOKENS': '6144'})
    def test_length_error_explains_budget(self):
        response = {'choices': [{'finish_reason': 'length', 'message': {'content': '{'}}]}
        with patch('client.request', return_value=response):
            with self.assertRaisesRegex(ValueError, 'max_tokens=6144'):
                client.chat('测试')

    @patch.dict('os.environ', {'LLM_MAX_TOKENS':'6144'})
    def test_per_request_budget_does_not_change_global_setting(self):
        import os
        response = {'choices':[{'finish_reason':'stop','message':{'content':'{}'}}]}
        with patch('client.request', return_value=response) as send:
            client.chat('compact', max_tokens=2048)
            self.assertEqual(send.call_args.args[1]['max_tokens'], 2048)
            client.chat('single')
            self.assertEqual(send.call_args.args[1]['max_tokens'], 6144)
        self.assertEqual(os.environ['LLM_MAX_TOKENS'], '6144')
