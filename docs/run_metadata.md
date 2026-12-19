# 模型调用审计字段

新增设计表 bi.call_text_summary_run，主结果表 successful_run_id 指向产生该结果的调用。
结果表按来源和总结版本保存，调用表按每次请求保存；重试和失败不能覆盖旧调用记录。

- run_id：每次请求唯一UUID；batch_id：一次批处理UUID；attempt_no：重试序号。
- model_name：API别名，例如qwen3-8b。model_id：实际模型，例如Qwen/Qwen3-8B-AWQ。
- model_revision：权重版本/提交号；不知道为NULL，不能用别名假装固定版本。
- quantization：AWQ 4bit；serving_engine/version：vLLM及其实际版本。
- service_instance：受控服务实例标识；不记录密钥。
- prompt_version/hash、code_revision：提示词版本与内容指纹、代码提交号。
- request_params_json：温度、输出上限、思考开关等有效参数，不包括密钥或完整原文。
- started_at/finished_at：客户端请求起止时间，统一存UTC，并在展示时转上海时间。
- duration_ms：客户端单调时钟测量总耗时，含网络、排队和生成，不等于GPU推理时长。
- api_request_id/response_model/finish_reason：服务实际返回的信息。
- prompt_tokens/completion_tokens/total_tokens：从API响应usage读取，不能用字数估算冒充实测。
- cached_tokens：仅服务明确返回时记录；未返回用NULL，不能认定为0。
- usage_json：保留原始usage以容纳不同vLLM版本的附加字段。
- status/error_code/error_message：请求与校验的结果，记录前清理敏感内容。

接口超时或断开时，服务可能已经消耗token但客户端拿不到usage，token列为NULL，
不能记成0。输出JSON校验失败仍记录已知usage，status标validation_failed。
finish_reason=length的请求不能被标为成功。所有重试都要计入吞吐/资源统计。
分段处理时每个分段和最终汇总请求分别记录，按run_id求和，不能重复计数。
本地部署token数量代表处理量，不等于API账单；机器成本需要单独核算。
请求生成token/秒若用completion_tokens/duration_ms，只是端到端吞吐，含排队，
不能称为模型纯生成速度。

当前状态：本次只补齐表设计，客户端尚未采集保存usage，批处理尚未写审计表，
新表DDL未执行。后续实施需先写running，再在成功、截断、校验失败或异常时更新运行记录。

## 主表融合调整

日常分析直接查 `bi.call_text_summary`。主表现在也包含最终成功调用的
batch_id、实际模型ID/版本/量化、服务引擎/版本、服务实例、提示词指纹、代码版本、
参数、请求起止时间、请求ID、返回模型、结束原因，以及输入/输出/总/缓存token和原始usage。
原有 model_name、prompt_version、duration_ms、successful_run_id 保留，不重复新增。

新建库用001；已经建好的主表执行 `sql/002_merge_run_metadata_into_summary.sql`。
不能靠重跑CREATE TABLE IF NOT EXISTS更新已有表。迁移不删表、不覆盖历史数据。
run表继续保存全部尝试，主表只保留成功那次的同一份元数据。
不要把主表token和run表token相加，否则重复计数；重试累计成本仅从run表汇总。
分块流程未实现，此次不添加会被误解为准确累计用量的字段。
迁移SQL尚未执行；客户端元数据采集和两表写入仍待接入。
