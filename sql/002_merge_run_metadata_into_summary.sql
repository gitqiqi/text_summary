-- 已有主表的增量迁移，不删除数据；各字段记录最终成功调用。
-- 不重复新增已有 model_name/prompt_version/duration_ms/successful_run_id。
ALTER TABLE bi.call_text_summary ADD COLUMN IF NOT EXISTS batch_id text;
ALTER TABLE bi.call_text_summary ADD COLUMN IF NOT EXISTS model_id text;
ALTER TABLE bi.call_text_summary ADD COLUMN IF NOT EXISTS model_revision text;
ALTER TABLE bi.call_text_summary ADD COLUMN IF NOT EXISTS quantization text;
ALTER TABLE bi.call_text_summary ADD COLUMN IF NOT EXISTS serving_engine text;
ALTER TABLE bi.call_text_summary ADD COLUMN IF NOT EXISTS serving_engine_version text;
ALTER TABLE bi.call_text_summary ADD COLUMN IF NOT EXISTS service_instance text;
ALTER TABLE bi.call_text_summary ADD COLUMN IF NOT EXISTS prompt_hash text;
ALTER TABLE bi.call_text_summary ADD COLUMN IF NOT EXISTS code_revision text;
ALTER TABLE bi.call_text_summary ADD COLUMN IF NOT EXISTS request_params_json text;
ALTER TABLE bi.call_text_summary ADD COLUMN IF NOT EXISTS started_at timestamp;
ALTER TABLE bi.call_text_summary ADD COLUMN IF NOT EXISTS finished_at timestamp;
ALTER TABLE bi.call_text_summary ADD COLUMN IF NOT EXISTS api_request_id text;
ALTER TABLE bi.call_text_summary ADD COLUMN IF NOT EXISTS response_model text;
ALTER TABLE bi.call_text_summary ADD COLUMN IF NOT EXISTS finish_reason text;
ALTER TABLE bi.call_text_summary ADD COLUMN IF NOT EXISTS prompt_tokens bigint;
ALTER TABLE bi.call_text_summary ADD COLUMN IF NOT EXISTS completion_tokens bigint;
ALTER TABLE bi.call_text_summary ADD COLUMN IF NOT EXISTS total_tokens bigint;
ALTER TABLE bi.call_text_summary ADD COLUMN IF NOT EXISTS cached_tokens bigint;
ALTER TABLE bi.call_text_summary ADD COLUMN IF NOT EXISTS usage_json text;

-- 时间统一保存UTC；token来自该次API响应usage，未取得时NULL。
-- 主表token仅表示successful_run_id对应的最终成功请求，不含失败重试和分块。
-- 所有尝试的累计用量请从run表单独聚合，不能与主表相加。
-- processed_at是结果持久化时间；finished_at是客户端请求完成时间。
-- 对已有历史行不填造数据，缺失元数据保持NULL。
