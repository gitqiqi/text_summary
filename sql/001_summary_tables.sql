-- 待在目标 Hologres 环境验证执行；不修改源表。
CREATE TABLE IF NOT EXISTS bi.call_text_summary (
    source_id bigint NOT NULL,
    summary_version text NOT NULL,
    source_msg_type text NOT NULL,
    source_msg_time timestamp,
    source_text_hash text NOT NULL,
    source_chars integer NOT NULL,
    summary_kind text NOT NULL,
    summary_text text,
    result_json text,
    quality_flags_json text,
    model_name text NOT NULL,
    prompt_version text NOT NULL,
    status text NOT NULL,
    error_code text,
    duration_ms bigint,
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
