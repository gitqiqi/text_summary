import unittest
from summarize import validate_result

class SummaryTests(unittest.TestCase):
    def result(self, quote):
        return {'summary':'咨询上午排课', 'scenarios':[{'code':'schedule_teacher',
                'state':'inquired','evidence':[{'quote':quote}]}],
                'facts':[], 'action_items':[], 'quality_flags':[], 'resolution':'unknown'}

    def test_real_quote(self):
        validate_result(self.result('上午能上吗'), '老师，上午能上吗？')

    def test_invented_quote_rejected(self):
        with self.assertRaises(ValueError):
            validate_result(self.result('已经安排好了'), '上午能上吗？')

    def test_unknown_label_rejected(self):
        result=self.result('上午能上吗')
        result['scenarios'][0]['state']='成交'
        with self.assertRaises(ValueError):
            validate_result(result, '上午能上吗？')

    def test_voice_cannot_invent_channel(self):
        result=self.result('上午能上吗')
        result['scenarios'][0]['evidence'][0]['speaker']='右'
        with self.assertRaises(ValueError):
            validate_result(result, '上午能上吗？', channels={'说话方':'上午能上吗？'})

    def test_quote_must_belong_to_channel(self):
        result=self.result('上午能上吗')
        result['scenarios'][0]['evidence'][0]['speaker']='右'
        with self.assertRaises(ValueError):
            validate_result(result, '上午能上吗？可以。', channels={'左':'上午能上吗？','右':'可以。'})
