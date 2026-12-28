import unittest
from datetime import datetime, timedelta, timezone
from conversation import split_sessions,build_context

class SessionTests(unittest.TestCase):
    def test_customer_content_gate_keeps_questions_and_employee_answers(self):
        from conversation import has_customer_content
        employee = self.row(1)
        self.assertFalse(has_customer_content([employee], {'a'}))
        customer = self.row(2)
        customer.update(from_id='b', receive_id='a', content='{"text":{"content":"好的"}}')
        self.assertFalse(has_customer_content([employee, customer], {'a'}))
        customer['content'] = '{"text":{"content":"孩子听不见声音"}}'
        self.assertTrue(has_customer_content([employee, customer], {'a'}))
        self.assertTrue(has_customer_content([employee], set()))

    def test_homework_followup_with_different_wording(self):
        import json
        a = self.row(1, chat_md5='chat1')
        b = self.row(2, 240, chat_md5='chat1')
        a['content'] = json.dumps({'text': {'content': '第13讲课程作业还未提交，请抽15分钟完成'}})
        b['content'] = json.dumps({'text': {'content': '作业提醒上线，本节课作业还没交，做完及时提交'}})
        self.assertEqual(len(split_sessions([a, b])), 1)
        b['content'] = json.dumps({'text': {'content': '第14讲作业还没交，做完及时提交'}})
        self.assertEqual(len(split_sessions([a, b])), 2)

    def test_old_or_completed_homework_does_not_reopen(self):
        import json
        a = self.row(1, chat_md5='chat1')
        b = self.row(2, 240, chat_md5='chat1')
        a['content'] = json.dumps({'text': {'content': '作业已经提交了'}})
        b['content'] = json.dumps({'text': {'content': '本节课作业没交，请完成'}})
        self.assertEqual(len(split_sessions([a, b])), 2)
        a['content'] = json.dumps({'text': {'content': '作业还未提交'}})
        b['msg_time'] = a['msg_time'] + timedelta(days=5)
        self.assertEqual(len(split_sessions([a, b])), 2)

    def test_acknowledgements_follow_previous_session_across_long_gap(self):
        import json
        for reply in ('OK', '好的', '好', '行', '好的，谢谢！', '嗯嗯', '收到'):
            with self.subTest(reply=reply):
                a = self.row(1, chat_md5='same-chat')
                b = self.row(2, 1440, chat_md5='same-chat')
                b.update(from_id='b', receive_id='a',
                         content=json.dumps({'text': {'content': reply}}))
                self.assertEqual(len(split_sessions([a, b])), 1)

    def test_acknowledgement_does_not_hide_new_issue_or_mix_chats(self):
        from conversation import is_acknowledgement
        a = self.row(1, chat_md5='chat1')
        b = self.row(2, 240, chat_md5='chat1')
        b['content'] = '{"text":{"content":"好的，但是我要退款"}}'
        self.assertFalse(is_acknowledgement(b))
        self.assertEqual(len(split_sessions([a, b])), 2)
        b.update(chat_md5='chat2', content='{"text":{"content":"好的"}}')
        self.assertEqual(len(split_sessions([a, b])), 2)

    def row(self,i,minutes=0,**kwargs):
        return dict(id=i,from_id='a',receive_id='b',room_id=None,
            msg_time=datetime(2026,9,1,tzinfo=timezone.utc)+timedelta(minutes=minutes),
            msg_type='text',content='{"text":{"content":"周末上午可以吗"}}',**kwargs)

    def test_both_directions_same_session_and_gap_split(self):
        a=self.row(1);b=self.row(2,10);b.update(from_id='b',receive_id='a')
        far=self.row(3,45); far['content']='{"text":{"content":"退款发票地址"}}'
        groups=split_sessions([far,b,a])
        self.assertEqual([len(g[1]) for g in groups],[2,1])

    def test_group_rooms_do_not_mix(self):
        a=self.row(1);b=self.row(2);a['room_id']='room1';b['room_id']='room2'
        self.assertEqual(len(split_sessions([a,b])),2)

    def test_voice_uses_transcript_not_json(self):
        row=self.row(1);row.update(msg_type='voice',all_channel_text='对的，上午。')
        key,messages=split_sessions([row])[0]
        context=build_context(key,messages,30)
        self.assertEqual(context['channels']['发送者1'],'对的，上午。')

    def test_missing_voice_and_unparsed_attachment_preserved(self):
        a=self.row(1);a.update(msg_type='voice');b=self.row(2);b.update(msg_type='image')
        key,messages=split_sessions([a,b])[0]
        context=build_context(key,messages,30)
        self.assertEqual(context['missing_count'],2)
        self.assertFalse(context['channels'])

    def test_revoked_excluded_and_hash_changes(self):
        a=self.row(1);b=self.row(2,is_revoke=1)
        key,messages=split_sessions([a,b])[0]
        self.assertEqual(len(messages),1)
        c=build_context(key,messages,30)
        a['content']='{"text":{"content":"改到下午"}}'
        d=build_context(key,messages,30)
        self.assertEqual(c['session_id'],d['session_id'])
        self.assertNotEqual(c['input_hash'],d['input_hash'])

    def test_evidence_location_uses_sender_and_source_message(self):
        from conversation import locate_evidence
        a=self.row(1);b=self.row(2);b.update(from_id='b',receive_id='a')
        key,messages=split_sessions([a,b])[0]
        context=build_context(key,messages,30)
        result={k:[] for k in ('scenarios','facts','action_items','learning_tags','need_tags','service_tags')}
        result['purchase_intent']={'evidence':[]}
        result['facts']=[{'evidence':[{'quote':'上午','speaker':'发送者1','time_text':None}]}]
        locate_evidence(result,context['messages'])
        evidence=result['facts'][0]['evidence'][0]
        self.assertEqual(evidence['source_message_ids'],[1])
        self.assertEqual(evidence['location_status'],'unique')
        self.assertIsNotNone(evidence['time_text'])

    def test_repeated_quote_is_not_falsely_unique(self):
        from conversation import locate_evidence
        key,messages=split_sessions([self.row(1),self.row(2)])[0]
        context=build_context(key,messages,30)
        result={k:[] for k in ('scenarios','facts','action_items','learning_tags','need_tags','service_tags')}
        result['purchase_intent']={'evidence':[]}
        result['facts']=[{'evidence':[{'quote':'上午','speaker':'发送者1'}]}]
        locate_evidence(result,context['messages'])
        self.assertEqual(result['facts'][0]['evidence'][0]['location_status'],'ambiguous')

    def test_unmatched_quote_preserved_without_invented_location(self):
        from conversation import locate_evidence
        key, messages = split_sessions([self.row(1)])[0]
        context = build_context(key, messages, 30)
        result = {k: [] for k in ('scenarios','facts','action_items','learning_tags','need_tags','service_tags')}
        result['purchase_intent'] = {'evidence': []}
        result['facts'] = [{'evidence': [{'quote': '没有这句话', 'speaker': '发送者1', 'time_text': '模型猜测时间', 'source_message_ids': [999]}]}]
        locate_evidence(result, context['messages'])
        evidence = result['facts'][0]['evidence'][0]
        self.assertEqual(evidence['location_status'], 'unverified')
        self.assertEqual(evidence['source_message_ids'], [])
        self.assertEqual(evidence['source_message_times'], [])
        self.assertIsNone(evidence['time_text'])
        self.assertIn('unverified_evidence', result['quality_flags'])

    def test_chat_md5_keeps_pair_together_despite_changed_fields(self):
        a = self.row(1, chat_md5='student-employee')
        b = self.row(2, 10, chat_md5='student-employee')
        b.update(from_id='changed', receive_id='other', room_id='different')
        groups = split_sessions([a, b])
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0][0], 'chat:student-employee')
        self.assertEqual(len(groups[0][1]), 2)

    def test_different_chat_md5_never_mix_same_parties(self):
        groups = split_sessions([self.row(1, chat_md5='chat1'), self.row(2, chat_md5='chat2')])
        self.assertEqual(len(groups), 2)

    def test_chat_md5_still_splits_on_time_gap(self):
        far = self.row(2, 45, chat_md5='chat1'); far['content']='{"text":{"content":"退款发票地址"}}'
        groups = split_sessions([self.row(1, chat_md5='chat1'), far])
        self.assertEqual(len(groups), 2)

    def test_employee_lookup_follows_sender_in_both_directions(self):
        a = self.row(1)
        b = self.row(2, 5)
        b.update(from_id='b', receive_id='a')
        key, messages = split_sessions([a, b])[0]
        context = build_context(key, messages, 30, employee_ids={'b'})
        self.assertEqual(context['speaker_roles'], {'客户1': '客户', '员工1': '员工'})
        self.assertEqual(context['messages'][0]['speaker_label'], '客户1')
        self.assertEqual(context['messages'][1]['speaker_label'], '员工1')

    def test_employee_only_messages_never_create_customer_speaker(self):
        key, messages = split_sessions([self.row(1), self.row(2)])[0]
        context = build_context(key, messages, 30, employee_ids={'a'})
        self.assertEqual(context['speaker_roles'], {'员工1': '员工'})
        self.assertEqual(len(context['channels']), 1)

    def test_no_employee_match_does_not_assume_customer(self):
        key, messages = split_sessions([self.row(1)])[0]
        context = build_context(key, messages, 30, employee_ids=set())
        self.assertEqual(context['speaker_roles'], {'未知1': '未知'})

    def test_two_employees_remain_employees(self):
        a, b = self.row(1), self.row(2)
        b.update(from_id='b', receive_id='a')
        key, messages = split_sessions([a, b])[0]
        context = build_context(key, messages, 30, employee_ids={'a', 'b'})
        self.assertEqual(context['speaker_roles'], {'员工1': '员工', '员工2': '员工'})

    def test_group_non_employee_is_unknown(self):
        row = self.row(1)
        row['room_id'] = 'group'
        key, messages = split_sessions([row])[0]
        context = build_context(key, messages, 30, employee_ids={'b'})
        self.assertEqual(context['speaker_roles'], {'未知1': '未知'})

    def test_role_mapping_changes_input_hash_not_session_id(self):
        key, messages = split_sessions([self.row(1)])[0]
        unknown = build_context(key, messages, 30, employee_ids=set())
        mapped = build_context(key, messages, 30, employee_ids={'a'})
        self.assertEqual(unknown['session_id'], mapped['session_id'])
        self.assertNotEqual(unknown['input_hash'], mapped['input_hash'])

    def test_related_text_can_bridge_normal_gap(self):
        a = self.row(1, 0, chat_md5='chat1')
        b = self.row(2, 60, chat_md5='chat1')
        b['content'] = '{"text":{"content":"所以明天继续测试"}}'
        self.assertEqual(len(split_sessions([a, b])), 1)

    def test_unrelated_text_still_splits_after_normal_gap(self):
        a = self.row(1, 0, chat_md5='chat1')
        b = self.row(2, 60, chat_md5='chat1')
        b['content'] = '{"text":{"content":"退款发票地址"}}'
        self.assertEqual(len(split_sessions([a, b])), 2)

    def test_related_gap_has_upper_bound(self):
        a = self.row(1, 0, chat_md5='chat1')
        b = self.row(2, 240, chat_md5='chat1')
        b['content'] = '{"text":{"content":"所以明天继续测试"}}'
        self.assertEqual(len(split_sessions([a, b])), 2)
