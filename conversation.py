"""会话分组与文字/语音上下文组装。"""
import hashlib
import json
import re
from datetime import timedelta


def conversation_key(row):
    chat_md5 = (row.get('chat_md5') or '').strip()
    if chat_md5:
        return 'chat:' + chat_md5
    room = (row.get('room_id') or '').strip()
    if room:
        return 'room:' + room
    parties = sorted({row.get('from_id'), row.get('receive_id')} - {None, ''})
    if len(parties) != 2:
        raise ValueError('私聊缺少明确的发送/接收方')
    return 'private:' + json.dumps(parties, ensure_ascii=False)


def _row_text(row):
    """用于分组的轻量文本；不调用模型，避免分组本身产生额外成本。"""
    if row.get('msg_type') in {'image', 'emoticon', 'file', 'video', 'location', 'card', 'system', 'revoke'}:
        return ''
    if row.get('msg_type') in ('voice', 'meeting_voice_call') and row.get('all_channel_text'):
        return str(row['all_channel_text'])
    try:
        content = json.loads(row.get('content') or '{}')
    except (ValueError, AttributeError, TypeError):
        content = row.get('content') if isinstance(row.get('content'), str) else {}
    values = []
    def collect(value):
        if isinstance(value, str) and value.strip():
            values.append(value.strip())
        elif isinstance(value, dict):
            for key in ('content', 'text', 'title', 'description', 'remark'):
                if key in value:
                    collect(value[key])
    collect(content)
    if values:
        return ' '.join(dict.fromkeys(values))
    return ''


def _related_text(previous, current):
    """判断相邻消息是否明显承接同一话题；不把普通礼貌词当承接。"""
    left, right = _row_text(previous), _row_text(current)
    if not left or not right:
        return False
    if re.search(r'(这个|那个|那|所以|然后|明天|后天|可以的|对的|是的|好的|继续|再看看|如果|但是|目前)', right):
        return True
    def terms(value):
        return {token for token in re.findall(r'[一二三四五六七八九十百千万\dA-Za-z]{2,}|[\u4e00-\u9fff]{2,}', value)
                if token not in {'你好', '谢谢', '好的', '可以', '对的'} }
    return bool(terms(left) & terms(right))


def _related_history(history, current):
    """用当前消息前的最多20条原文判断跨较长间隔是否仍是同一事项。"""
    right = _row_text(current)
    if not right:
        return False
    # 重复催交常用不同措辞，不能依赖整段中文完全相等。
    homework = re.compile(r'作业|课后练习|练习题')
    followup = re.compile(r'未提交|未交|没交|还没|完成|提交|做完|补交|催|提醒|下课后做')
    def lessons(value):
        return set(re.findall(r'第\s*([0-9一二三四五六七八九十百]+)\s*[讲课]', value))
    if homework.search(right) and followup.search(right):
        for previous in reversed(history[-20:]):
            left = _row_text(previous)
            if not homework.search(left) or not followup.search(left):
                continue
            # 只关联近期未完成作业，不把很久以前或已完成的作业重新打开。
            if current['msg_time'] - previous['msg_time'] > timedelta(days=3):
                continue
            if re.search(r'已(?:经)?(?:提交|交了|完成)|作业交齐|作业完成了', left):
                continue
            left_lessons, right_lessons = lessons(left), lessons(right)
            if left_lessons and right_lessons and left_lessons.isdisjoint(right_lessons):
                return False
            return True
    right_terms = {token for token in re.findall(r'[一二三四五六七八九十百千万\dA-Za-z]{2,}|[\u4e00-\u9fff]{2,}', right)
                   if token not in {'你好', '谢谢', '好的', '可以', '对的'} }
    if not right_terms:
        return False
    for previous in history[-20:]:
        left = _row_text(previous)
        left_terms = {token for token in re.findall(r'[一二三四五六七八九十百千万\dA-Za-z]{2,}|[\u4e00-\u9fff]{2,}', left)
                      if token not in {'你好', '谢谢', '好的', '可以', '对的'} }
        if len(right_terms & left_terms) >= 1:
            return True
    return False


def is_acknowledgement(row):
    """只识别整句确认，不能把“好的，但是想退款”误作附和。"""
    value = re.sub(r'[\s，。！？,.!?、~～👍👌]+', '', _row_text(row)).casefold()
    return value in {'ok', 'okay', '好', '好的', '好啊', '好呀', '好哒', '好嘞',
                     '行', '行的', '可以', '可以的', '嗯', '嗯嗯', '是的', '对',
                     '对的', '收到', '明白', '明白了', '知道了', '了解', '了解了',
                     '谢谢', '好的谢谢', '好谢谢', 'ok谢谢', '收到谢谢'}


def split_sessions(rows, gap_minutes=30, *, related_gap_minutes=180):
    if gap_minutes <= 0 or related_gap_minutes < gap_minutes:
        raise ValueError('会话间隔参数无效')
    groups = {}
    for row in rows:
        if row.get('is_revoke') not in (None, 0) or row.get('del_flag') not in (None, 0):
            continue
        key = conversation_key(row)
        groups.setdefault(key, []).append(row)
    sessions = []
    for key, messages in groups.items():
        messages.sort(key=lambda r: (r['msg_time'], r['id']))
        current = []
        for row in messages:
            split = False
            if current:
                gap = row['msg_time'] - current[-1]['msg_time']
                if is_acknowledgement(row):
                    # 确认语归入同一聊天中最近的会话，不单独创建新段。
                    split = False
                elif gap > timedelta(minutes=related_gap_minutes):
                    # 长间隔不再单独决定拆分；同一 chat_md5 的前20条消息仍有主题承接时合并。
                    split = not _related_history(current, row)
                elif gap > timedelta(minutes=gap_minutes) and not (
                        _related_text(current[-1], row) or _related_history(current, row)):
                    split = True
            if split:
                sessions.append((key, current))
                current = []
            current.append(row)
        if current:
            sessions.append((key, current))
    return sorted(sessions, key=lambda pair: (pair[1][0]['msg_time'], pair[0]))


def message_text(row):
    typ = row['msg_type']
    if typ in {'image', 'emoticon', 'file', 'video', 'location', 'card', 'system', 'revoke'}:
        return f'[未解析的消息类型:{typ}]', 'unsupported'
    if typ in ('voice', 'meeting_voice_call'):
        value = row.get('all_channel_text')
        return (value, 'transcript') if value and value.strip() else ('[语音尚无有效转写]', 'missing_transcript')
    value = _row_text(row)
    if value:
        return value, 'text'
    if typ in ('text', 'quote', 'chatroom_text'):
        return '[文字消息结构无法解析]', 'unparsed_text'
    return f'[未解析的消息类型:{typ}]', 'unsupported'


def participant_roles(messages, employee_ids):
    """员工由目录匹配；仅明确一对一且恰有一个员工时推定另一方为客户。"""
    participants = {value for row in messages for value in
                    (row.get('from_id'), row.get('receive_id')) if value}
    roles = {value: ('员工' if value in employee_ids else '未知') for value in participants}
    if (len(participants) == 2 and not any(row.get('room_id') for row in messages)
            and sum(value in employee_ids for value in participants) == 1):
        roles = {value: ('员工' if value in employee_ids else '客户') for value in participants}
    return roles


def has_customer_content(messages, employee_ids):
    """仅在数据库能明确识别客户时过滤；身份不明仍交给分析，避免漏判。"""
    roles = participant_roles(messages, employee_ids)
    if not roles or '未知' in roles.values():
        return True
    return any(roles.get(row.get('from_id')) == '客户'
               and message_text(row)[1] in ('text', 'transcript')
               and not is_acknowledgement(row) for row in messages)


def build_context(key, messages, gap_minutes, *, employee_ids=None):
    roles = participant_roles(messages, employee_ids) if employee_ids is not None else {}
    senders = {}
    role_counts = {}
    speaker_roles = {}
    channels = {}
    timeline = []
    details = []
    for row in messages:
        sender = row.get('from_id')
        # 无发送者时按消息隔离，不能把所有未知发送者合成一个人。
        sender_key = sender or f'unknown-message-{row["id"]}'
        if sender_key not in senders:
            role = roles.get(sender, '未知')
            if employee_ids is None:
                label = f'发送者{len(senders)+1}'
            else:
                role_counts[role] = role_counts.get(role, 0) + 1
                label = f'{role}{role_counts[role]}'
            senders[sender_key] = label
            speaker_roles[label] = role
        label = senders[sender_key]
        text, status = message_text(row)
        if status in ('text', 'transcript'):
            channels.setdefault(label, []).append(text)
        stamp = row['msg_time'].isoformat()
        timeline.append(f'[message_id={row["id"]} time={stamp} speaker={label} type={row["msg_type"]}]\n{text}')
        details.append(dict(source_message_id=row['id'],sender_id=sender,speaker_label=label,
                            msg_time=stamp,msg_type=row['msg_type'],text_status=status,text=text))
    session_id = hashlib.sha256(json.dumps([key,messages[0]['id'],gap_minutes,'session-group-v2-related-text'],ensure_ascii=False).encode()).hexdigest()
    digest = hashlib.sha256(json.dumps({'messages': details, 'speaker_roles': speaker_roles},ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    return dict(session_id=session_id,conversation_key=key,input_hash=digest,
                timeline='\n'.join(timeline),speaker_roles=speaker_roles,channels={k:'\n'.join(v) for k,v in channels.items()},
                messages=details,missing_count=sum(d['text_status'] not in ('text','transcript') for d in details))


def locate_evidence(result, messages):
    """逐条匹配原文，确定证据来源；同说话方重复引文保留所有候选，不猜唯一定位。"""
    for domain in ('scenarios','facts','action_items','learning_tags','need_tags','service_tags','purchase_intent'):
        items = [result['purchase_intent']] if domain == 'purchase_intent' else result[domain]
        for item in items:
            for evidence in item.get('evidence', []):
                matches = [m for m in messages if m['speaker_label'] == evidence['speaker']
                           and m['text_status'] in ('text','transcript')
                           and evidence['quote'] in m['text']]
                if not matches:
                    flags = result.setdefault('quality_flags', [])
                    if 'unverified_evidence' not in flags:
                        flags.append('unverified_evidence')
                evidence['verification_status'] = 'verified' if matches else 'unverified'
                evidence['source_message_ids'] = [m['source_message_id'] for m in matches]
                evidence['source_message_times'] = [m['msg_time'] for m in matches]
                evidence['location_status'] = ('unique' if len(matches) == 1 else 'ambiguous') if matches else 'unverified'
                # 消息级定位由原文程序匹配生成；不使用模型猜测的时间。
                evidence['time_text'] = matches[0]['msg_time'] if len(matches) == 1 else None
    return result
