# 会话组汇总：新版入口与目标表

业务单位为原始会话区间，入口为 summarize_sessions.py。
本次只清理仓库旧文件，不执行数据库删表或迁移。

## 来源与分组

book.we_chat_data 为上下文来源：实际样本确认文字结构是 content.text.content，
语音id和bi.call_to_text.id一致；原表msg_time为带时区时间。
群聊按非空room_id；私聊按双向from_id/receive_id组合，发送顺序不影响会话身份。
chat_md5保留在读取数据中，尚未证明跨所有数据的唯一语义，不直接用作唯一分组依据。
身份缺失明确报错，不将未知私聊拼在一起。
同一组按msg_time,id排序，相邻消息间隔超过gap-minutes（默认30）划新段。
这一间隔为试跑规则，待业务核准；不是已经验证的最佳会话定义。
撤回/删除标记非0的行排除。读取边界附近未闭合会话跳过并报告，需扩大padding-hours重跑。
只总结目标时间范围内有voice的会话；纯文字会话和独立完整电话不是本入口目标。

文字使用原消息；voice关联合并转写，保留发送方；缺失转写/附件保持占位和计数。
meeting_voice_call不猜测声道与消息发送方关系，在本入口作为未解析电话占位，
后续仍需独立完整通话入口。每个发送者使用组内稳定编号，可从明细表回查原ID。

## 两张新表

手动执行 sql/003_conversation_tables.sql：
- bi.chat_session_summary：会话键、起止时间、分组间隔、消息/语音/未解析数量、
  输入指纹、摘要及全部标签JSON、模型/提示词信息、起止时间、耗时与token。
- bi.chat_session_message：会话版本下每条来源消息的ID、发送者、编号、时间、类型、
  解析状态、实际总结文本。主表和明细同一事务提交。
标签暂保留JSON，不声称已有标签展开统计表。
主表键为session_id+summary_version；相同组同版本且input_hash相同跳过。
session_id由会话键、首消息ID、分组间隔和规则版本生成。
晚到消息导致首消息变化或会话合并时可能生成新session_id，历史结果不会自动失效；
生产日统计前必须完成受影响时间段的替换/失效策略，本版尚未实现。
主表只保存最新成功运行，错误在终端显示且不覆盖旧成功结果，没有失败尝试历史。

## 首次试跑

先git pull并保持模型服务运行，.env仍使用原数据库配置。
先按用户已核对的消息圈定会话，避免一次读取全表：

```bash
.venv/bin/python summarize_sessions.py \
  --start 2026-09-01T00:00:00+08:00 \
  --end 2026-09-01T01:00:00+08:00 \
  --anchor-id 373790841 --limit 1
```

默认前后各取24小时上下文，再按30分钟空闲切段，不是把48小时拼成一份。
确认预览后，同命令追加 --write 写两张新表。预览不需要创建新表。
不传anchor-id可圈定时间范围全部会话，但max-messages默认20000，超过会拒绝执行，
不会只取前N条冒充完整上下文。按资源调整上限或缩小时间区间。
输出会包含真实摘要与来源ID，只在受控终端保存。

本地17项测试通过，原表小样本查询成功；未在服务器vLLM验证会话版，
未执行新表DDL/写入。源表查询可能慢，可先由运维确认日期/会话字段索引。
长会话仍受现有6000字符限制，超限明确报错，分段总结和token预算预检查尚未实现。

引文未逐字匹配原文时不再中止保存：证据标记 verification_status=unverified，
会话 quality_flags 加入 unverified_evidence。无法定位的证据 location_status=unverified，
source_message_ids/source_message_times 为空数组，time_text=null；统计时可按此标记筛选。
非空引文、合法说话方和标签结构校验仍保留。无需修改数据库表。

场景 code/state 在生成时通过 JSON Schema 枚举约束。若接口仍返回无效值，
分别降级为 other/unknown，原值保存在 raw_code/raw_state，
quality_flags 加入 invalid_scenario_label，不因此中止会话保存。
统计时可单独筛选该标记进行复核，不将无效状态推断为成交等业务状态。

诉求、服务的无效类别降级为 other，服务无效状态降级为 unknown；
学习类别/标签不匹配时二者标为 unknown。原值保存在 raw_category/raw_tag/raw_state，
分别增加 invalid_need_label、invalid_service_label、invalid_learning_label 质量标记。
这些回退不推断业务含义，统计时应将质量异常单独列出。

运行信息精简：request_params_json 只保存模型、温度、输出长度、思考开关及输出格式类型，
不重复保存完整 JSON Schema。终端 usage 不打印 request_params_json 和 usage_json，
保留模型、请求 ID、提示词哈希、起止时间、耗时及各项 token 数。
数据库现有字段无需变更，历史记录不会自动清理。

精简版 session-v3-education-compact：生成时限制场景4项、补充事实4项、待办3项、
学习标签6项、诉求4项、服务3项，每项证据最多2条。优先一条短引文，合并重复背景，
会话证据时间交由程序补充，模型不重复生成消息ID与时间。
超过覆盖额度时提示 output_scope_limited；标签可能不覆盖所有次要事项。
使用新的默认 summary_version 保留与旧版本的区别，无需改表。

批量预览先在目标区间筛选有语音的会话对象（最多 limit 个私聊对象/群），
再仅读取这些对象在 padding 范围内的消息，按 gap 划分会话组，最多总结 limit 组。
不再读取该时间段全库所有对象的上下文。一个对象可能包含多个会话组；
边界不完整或已处理的组会跳过，本轮结果可能不足 limit，limit 仍是上限。
max-messages 仍保留，用于保护选中对象的上下文不被截断。

聊天对象统一以 chat_md5 标识：它对应同一学生与员工的完整聊天记录。
批量先选目标时间段有语音的最多 limit 个 chat_md5，再用这些值读取前后上下文；
anchor-id 也使用锚点消息的 chat_md5 查询。相同 chat_md5 内按 gap-minutes 划分会话组，
不把跨多天的完整聊天历史直接塞给模型。空 chat_md5 不进入批量候选，锚点缺失时明确报错。
会话键变为 chat:<chat_md5>，生成的 session_id 与旧的双方ID分组版本不同；旧结果不自动删除。


身份映射版 session-v5-education-db-roles：当前实际员工目录为 book.we_user，
按 user_id 精确匹配所选消息的 from_id/receive_id；不取员工姓名、电话等无关字段。
历史消息不按当前在职/启用/删除状态过滤员工身份。查询目录失败会报错，不悄悄改用模型猜测。
一对一聊天恰有一个员工时另一方标客户；双方均匹配则都是员工；无人匹配、群内未匹配者标未知。
客户不自动细分为家长或学生，员工不自动细分为授课老师。
模型输入有稳定的员工1/客户1/未知1标签及speaker_roles；result_json也保存程序产生的speaker_roles。
原始账号ID仍由chat_session_message.sender_id保留。角色未知时增加role_uncertain。
角色映射参与input_hash；新增summary_version避免混用旧输出。无需改表。
本地角色分配与输入传递测试通过，生产抽查5条消息确认user_id可匹配；尚未在服务器模型验证身份约束效果。


## 两阶段会话总结（session-v6-education-two-stage）

1. extraction.py 使用 prompts/extract_facts_v1.txt 提取原文片段、说话方、陈述类型及明确动作。
   没有提取到就返回空数组；不按关键词补标签，不把建议或咨询自动变成待办。
2. 第二步仅接收已提取片段与数据库身份，不重新读取全部原始聊天；选择有依据的业务标签。
   没有适用标签时返回[]，不强制覆盖类别或凑满数量。
3. 分类阶段 facts/action_items 的 Schema maxItems=0；程序用提取阶段的结果填入这两个字段。
   facts.statement保留“说话方：原文”，不在分类时改写政策条件。最终摘要仍由模型生成，需人工抽检其忠实性。
4. 第一阶段没有事实和动作时，直接返回空标签/空待办，不调用分类；quality_flags记录extraction_empty。
5. 动作期限须逐字出现在该动作的证据里；否则due_text清空并标unverified_deadline。
   这是原文一致性检查，不能单凭字面匹配证明该时间就是期限，仍依赖第一阶段识别。

原有引文不匹配标unverified的行为保持：不因逐字匹配失败阻断整组。
第一阶段也可能误提取或遗漏，不会因为分了两步就保证语义正确；模型没有提取的事实不会在分类阶段自动补全。
最多提取12个观察项、3个明确动作；补充事实输出前4项，超出时标output_scope_limited。

会话一般调用模型两次，可能增加延迟及token。usage中token为两步之和；任一步用量缺失则合计记null，
不当成0。duration_ms为整条流水线耗时，usage_json记录两阶段各自请求ID、用量和时间，
request_params_json只记录两步的简短配置，不保存完整Schema。顶层api_request_id为最后一步请求ID。
失败不保存部分结果；原有上下文长度和输出截断保护继续保留。
默认summary_version=session-v6-education-two-stage、prompt_version=education-v6-two-stage；无需改表。
对照检查脚本也会走两阶段，本地测试为程序行为验证，服务器真实模型效果尚待验证。

缺失依据的处理：模型返回的项目若没有evidence数组或没有非空quote，程序省略该项，
保留其他有效结果并标记omitted_ungrounded_items，不中断会话，也不补造证据。
非未知购买意向若无依据则回到unknown。已有非空引文但未逐字匹配仍按unverified处理。
这只是检查有没有引文，不代表已验证引文支持语义；说话方校验与残缺JSON保护仍保留。

学习标签 Schema 已简化为字符串 category/tag/value，由程序校验类别与标签的合法配对。
之前的 anyOf 配对约束对8B模型过严，可能导致所有learning_tags返回空；新版本会保留明确学习事实，
不匹配的标签仍会被标记/省略。已有5347条空标签不会自动补写，需要重新跑这些会话。
