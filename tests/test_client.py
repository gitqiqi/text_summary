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
