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
