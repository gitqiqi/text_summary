-- 待在目标 Hologres 环境验证执行；不修改源表。
CREATE TABLE IF NOT EXISTS bi.call_text_summary (
    source_id bigint NOT NULL,
    summary_version text NOT NULL,
    source_msg_type text NOT NULL,
    source_msg_time timestamp,
    source_text_hash text NOT NULL,
    source_chars integer NOT NULL,
    summary_kind text NOT NULL,
    successful_run_id text,
    summary_text text,
    result_json text,
    quality_flags_json text,
    model_name text NOT NULL,
    prompt_version text NOT NULL,
    status text NOT NULL,
    error_code text,
    duration_ms bigint,
    batch_id text,
    model_id text,
    model_revision text,
    quantization text,
    serving_engine text,
    serving_engine_version text,
    service_instance text,
    prompt_hash text,
    code_revision text,
    request_params_json text,
    started_at timestamp,
    finished_at timestamp,
    api_request_id text,
    response_model text,
    finish_reason text,
    prompt_tokens bigint,
    completion_tokens bigint,
    total_tokens bigint,
    cached_tokens bigint,
    usage_json text,
    processed_at timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (source_id, summary_version)
);

-- 每个关键事实/需求/承诺/待办的原文依据；不把建议当作待办。
CREATE TABLE IF NOT EXISTS bi.call_text_summary_evidence (
    source_id bigint NOT NULL,
    summary_version text NOT NULL,
    item_no integer NOT NULL,
    item_type text NOT NULL,
    statement text NOT NULL,
    speaker_label text,
    role_label text,
    start_seconds double precision,
    end_seconds double precision,
    source_quote text NOT NULL,
    PRIMARY KEY (source_id, summary_version, item_no)
);

-- 多维统计明细：每个来源、版本、标签域中的一项一行。
-- 不对 scope=其他机构 的意向计算本机构转化，不把消息量当作学生人数。
CREATE TABLE IF NOT EXISTS bi.call_text_summary_tag (
    source_id bigint NOT NULL,
    summary_version text NOT NULL,
    domain text NOT NULL,
    item_no integer NOT NULL,
    category text NOT NULL,
    tag_code text,
    tag_value text,
    state text,
    scope text,
    reported_by text,
    subject text,
    knowledge_point text,
    time_scope text,
    evidence_json text NOT NULL,
    PRIMARY KEY (source_id, summary_version, domain, item_no)
);

-- 每次请求独立记录，包括失败与重试；结果表是业务结果，本表是运行审计。
-- chunk_no=0 表示未分块；未来分块汇总请求也须单独记账，不能只记最终请求。
CREATE TABLE IF NOT EXISTS bi.call_text_summary_run (
    run_id text NOT NULL,
    batch_id text NOT NULL,
    source_id bigint NOT NULL,
    summary_version text NOT NULL,
    chunk_no integer NOT NULL DEFAULT 0,
    attempt_no integer NOT NULL DEFAULT 1,
    model_name text NOT NULL,
    model_id text,
    model_revision text,
    quantization text,
    serving_engine text,
    serving_engine_version text,
    service_instance text,
    prompt_version text NOT NULL,
    prompt_hash text,
    code_revision text,
    request_params_json text,
    source_text_hash text,
    started_at timestamp NOT NULL,
    finished_at timestamp,
    duration_ms bigint,
    api_request_id text,
    response_model text,
    finish_reason text,
    prompt_tokens bigint,
    completion_tokens bigint,
    total_tokens bigint,
    cached_tokens bigint,
    usage_json text,
    status text NOT NULL,
    error_code text,
    error_message text,
    PRIMARY KEY (run_id)
);

-- 以下字段直接包含在新建主表定义中（见主表）；现有部署需单独执行兼容迁移，
-- CREATE TABLE IF NOT EXISTS 不会给已存在表补字段。
