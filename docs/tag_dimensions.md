# 多维标签 v4：边界版

提示词与校验包含以下维度：

| 输出字段 | 标签范围 |
| --- | --- |
| scenarios | 业务主题（含健康影响上课、暂缓决定）与其他/上下文不足 |
| learning_tags | 学习背景、知识掌握、课程适应、课堂表现、课后落实、学习目标 |
| need_tags | 时间冲突、时间不足、预算、选师、班型、辅导、陪伴、设备、教材、课程形式、身体状况影响安排、其他 |
| purchase_intent | 明确购买/考虑中/明确拒绝/未知；本机构与其他机构分开 |
| service_tags | 回访、资料、测评、排课、辅导、作业、技术、物流、退款、开票、交接、异议处理、其他 |
| action_items | 明确提出或约定的动作、负责人原称谓、期限原文、条件 |
| quality_flags | 上下文不足、转写疑点、身份不明、陈述冲突 |

完整枚举和边界在 prompts/education_summary_v2.txt（文件名保留，内容已重整为v4）。
所有非未知意向及标签都需原文证据；有证据不等于语义一定正确，仍需人工抽检。
学习情况是本次反馈，不是学生永久画像；分数不直接映射学习能力等级。
多个孩子没有明确归属时不合并人物。员工身份已按book.we_user.user_id匹配消息账号；客户不等于某个唯一学生，仍不能直接统计学生人数。
意向没有百分比评分，不代替订单状态。不同来源、时间的反馈保留差异，不取最后一句覆盖历史。

当前按会话组保存：`bi.chat_session_summary.result_json` 包含标签与证据，
`bi.chat_session_message` 保存来源消息。暂未单独展开标签明细表。
会话主表融合模型版本、运行时间和token信息。失败在终端报告，不保留失败调用历史。

后续统计口径建议：
- 场景量：同一summary_version下按session_id与场景code去重；不要按证据条数计数。
- 学习问题：按学科/知识点/反馈来源分组；不能推成患病或人格标签。
- 意向分布：只统计有明确客户归属和意向证据的记录，unknown单独报告。
- 解决率：resolved/(resolved+partially_resolved+unresolved)，另报unknown数量；需抽检状态准确性。
- 待办：按动作与明确状态统计，不把每次重复提及当成新任务。
- 转化率：关联实际订单及支付退款事件并确定归因窗口，不能用意向标签代替成交。

本地结构与评测工具测试通过；v4尚未在服务器8B模型实测，不代表标签准确率已提高。
输出截断仍会报错，不保存残缺JSON。
长文本分块流程未实现。已有结果不会自动升级或重算。


## v4边界调整

- 场景：新增 health_constraint（健康对上课的限制）、decision_followup（明确暂缓决定或观察后再决定）。
- 学情：保持原有六类，健康不塞入adaptation；category/tag在生成时约束合法配对。
- 客户诉求：保持现有类别，health_schedule承接实际健康限制；class_level承接分班咨询，course_format承接授课形式/人数咨询。
- 事实kind：新增background、policy、suggestion，避免背景或老师介绍的政策被当成客户need。
- 待办：nature仅requested/agreed/committed/conditional，普通咨询不能用inquired伪装待办。
- 服务：普通课程/政策介绍允许service_tags为空，不强行添加跟进状态。
- 结果：未见身体恢复、未开始测试并不自动表示客服问题unresolved。

这次没有按“健康”等关键词在客户端强制改写标签；否定、提问、历史情况仍需模型结合上下文理解。
JSON Schema只保证格式、枚举和配对合法，不能保证语义正确。
新增类别/事实类型均位于result_json，无需改表。默认summary_version为session-v4-education-boundaries，
prompt_version为education-v4-boundaries；不要混合新旧版本直接计算趋势。

## 对照检查

在模型服务已运行的服务器执行：

```bash
.venv/bin/python scripts/evaluate_boundaries.py
```

它只向模型发送两组匿名对照样本，不读取或写入数据库：健康/退课政策、分班/明天测试。
每组输出模型结果及未通过的检查项，最后输出passed_checks/total_checks；不通过时退出码为1。
这是19项已知边界的命中检查，不是整体标签精确率、召回率，更不能替代独立的人工标注样本评估。
案例已出现在提示词中，属于已知错误回归检查，不能用于宣称对新会话的泛化准确率。


## 两阶段更新

当前会话入口先提取再分类，默认版本session-v6-education-two-stage。
没有事实就不执行分类，不强制打标签。第二阶段只选择标签，facts保留第一阶段原话，
action_items来自第一阶段明确动作。没有相应期限依据则留null，而非猜测。
数据库身份映射继续使用。请用同一批真实会话比较误标、漏标和摘要忠实性；
程序测试通过并不代表模型准确率达标。
