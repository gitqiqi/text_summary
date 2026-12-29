# text_summary

文本总结项目：通过本地 Qwen 模型生成摘要，使用 vLLM 提供底层推理服务。
不读取业务数据库，不修改已有项目的 Python 环境。默认加载 Qwen3-8B-AWQ，
模型别名为 `qwen3-8b`。

## Linux GPU 服务器部署

适用于当前 x86_64 / Python 3.12 / NVIDIA A10 服务器。先确认 `nvidia-smi` 正常。
默认显存预算为整卡的 45%，上下文 16384 tokens，最多同时执行一个序列，
关闭 CUDA Graph 以减少额外显存。共享显卡的空闲显存会变化，这些参数仍需实测。

将本项目上传到 `/home/wenba/laiqiqi/text_summary` 后执行：

```bash
cd ~/laiqiqi/text_summary
bash scripts/install.sh
cp .env.example .env
bash scripts/serve.sh
```

首次启动从魔搭下载模型，需要服务器能联网；缓存保存在项目 models/。
保留终端观察日志，出现 Application startup complete 后，在另一个终端检查：

```bash
cd ~/laiqiqi/text_summary
python3 client.py --check
python3 client.py '用一句话总结：客户希望了解基础版，尚未决定购买。'
```

当前 requirements 声明兼容范围，尚未锁定服务器验证版本；安装脚本会保存
实际版本到 requirements.installed.txt。依赖安装、模型下载或 GPU 初始化失败时，
保留完整错误输出，不要修改 call_to_text/venv 中的 torch。

## 后台运行与停止

前台验证成功后按 Ctrl+C 停止，再启动后台进程：

```bash
mkdir -p logs
nohup bash scripts/serve.sh > logs/server.log 2>&1 &
echo $! > logs/server.pid
tail -f logs/server.log
```

默认服务只监听本机的 `18000` 端口。已有 `.env` 不会自动更新，升级后请将其中的 `PORT` 改为 `18000`。停止时先用 `ps -p "$(cat logs/server.pid)" -o pid,args`
确认是本服务，再执行 `kill "$(cat logs/server.pid)"`。不要重复启动。
长期运行建议由运维配置 systemd 或容器管理。

## 其他项目接入

API 地址：`http://127.0.0.1:18000/v1`，模型名：`qwen3-8b`。
业务客户端可使用标准 HTTP 或 OpenAI SDK，无需安装 vLLM。
同机多个项目共享这一个服务，推理任务会排队。

独立客户端支持环境变量 `LLM_BASE_URL`、`LLM_MODEL`、`LLM_API_KEY`。
服务端 `.env` 不会被客户端自动读取；配置认证时客户端需显式设置密钥。
跨服务器调用应由运维设置内网监听、防火墙和 API_KEY。
文本总结逻辑位于本项目；通话转写和业务数据库写入仍由 call_to_text 负责。

已修改的 call_to_text 总结入口可配置：

```bash
export SUMMARY_BACKEND=vllm
export SUMMARY_BASE_URL=http://127.0.0.1:18000/v1
python3 summarize_call.py examples/call_transcript.txt --model qwen3-8b
```

## 本地验证

Mac 上无需安装 vLLM，可检查客户端和启动参数组装：

```bash
python3 -m unittest discover -s tests -v
bash -n scripts/install.sh scripts/serve.sh
```

这些检查不代表 GPU 推理成功；目标服务器部署仍需上面的真实验证。

参考：[Qwen 官方 vLLM 部署说明](https://qwen.readthedocs.io/en/stable/deployment/vllm.html)。

## 文本总结

服务启动后，可直接总结 UTF-8 文本文件：

```bash
python3 summarize.py examples/text.txt
```

总结仅基于原文，提取主题、要点、结论和待办。当前入口最多 6000 字，超长文本明确报错。

## 会话上下文总结

安装数据库客户端依赖，在 `.env` 补充 `DB_HOLOGRES_*` 连接信息：

```bash
.venv/bin/python -m pip install -r requirements-client.txt
.venv/bin/python summarize_sessions.py \
  --start 2026-09-01T00:00:00+08:00 \
  --end 2026-09-01T01:00:00+08:00 \
  --anchor-id 373790841 --limit 1
```

默认只预览，不写库。确认后手动创建 `sql/003_conversation_tables.sql` 中两张表，
同命令追加 `--write`，将会话总结和来源明细同一事务保存。
会话分组、来源关联、时间边界和限制见 `docs/conversation_pipeline.md`。
多维标签含义见 `docs/tag_dimensions.md`，抽样方法见 `docs/sampling_100k.md`。
提示词为 `prompts/education_summary_v2.txt`（内容已扩展至多维会话模式）。
`client.py` 与 `summarize.py` 是共用的请求和校验组件。

## 验证范围

本地客户端、标签、证据与会话分组测试通过。目标服务器会话推理与数据库写入
仍需小批量验证。长会话分块、晚到消息引发的历史分组合并/失效尚未实现。

输出额度默认 6144 tokens，可通过 `.env` 中 `LLM_MAX_TOKENS=6144` 调整。
若报输出截断，程序不保存不完整结果；可增加额度，但输入与输出合计不得超过
服务端 max_model_len（当前配置 16384）。修改客户端额度不需要重启 vLLM。


标签/提示词边界版 v4：先区分背景、询问、政策、建议和明确动作，再抽取业务标签；
新增健康限制和暂缓决定场景，生成时约束学习类别与标签配对。
更新后建议先运行 `.venv/bin/python scripts/evaluate_boundaries.py` 检查已知误判，
再预览真实会话。此检查不写数据库，也不代表整体准确率。说明见 docs/tag_dimensions.md。


会话总结现采用两阶段：先提取原话事实与明确动作，再按已提取内容分类。
未提取到就留空，不补“最接近”的标签；事实与待办由第一阶段填入，分类阶段不能新增。
默认版本为 session-v6-education-two-stage，无需改表或重启vLLM；一般每组调用两次模型，
用量合计保存，准确性仍需服务器样本验证。单文本/通话入口暂保持原流程。

## 近3天全量入库与日常调度

`bash run_daily.sh` 会写数据库：默认按北京时间读取昨天及更早的3个完整自然日，跳过今天的数据，
与call_to_text的LOOKBACK_DAYS=3自然日窗口一致（如服务器使用其他时区，应设置SUMMARY_TIMEZONE对齐）。
遍历窗口内所有有语音、非空chat_md5的聊天对象，每个对象独立读取完整上下文并划分会话组，
没有10组上限；单组推理失败继续，单聊天读取/写入失败继续其他聊天，最终失败数非零时退出码为1。
相同版本已成功且input_hash未变化的会话自动跳过，失败或后续补齐转写可在下轮重试。
日志：logs/summary_daily_YYYY-MM-DD.log。批次锁防重复；超大单聊天仍会明确报错，不截断。
边界不完整的组仍跳过；会话开始边界变化可能产生新session_id，历史结果不自动清理。
长会话超过模型输入上限仍会失败，日志会保留，不能把最终退出失败当成全量完成。

服务器先拉取代码，手动启动第一轮：

```bash
git pull
mkdir -p logs
nohup bash run_daily.sh > logs/summary_daily_launcher.log 2>&1 < /dev/null &
# 查看本轮处理进度
tail -f logs/summary_daily_$(date +%F).log
```

日常任务建议接在转写成功后执行。`crontab -e`将原00:10那条替换为以下一行，
不是额外增加一条；原00:40历史任务和01:00其他项目任务保持：

```cron
10 0 * * * /bin/bash /home/wenba/laiqiqi/text_summary/scripts/run_after_transcription.sh >> /home/wenba/laiqiqi/call_to_text/logs/manual_daily_shard1.log 2>&1
```

该脚本沿用原转写锁与参数，只有转写命令成功退出才执行总结。它不保证停止并行的历史转写任务，
vLLM和转写仍共用GPU，应维持现有可用显存预算。不要同时保留原00:10任务以免重复转写。
历史会话超过3天后不再自动重试；请从日志检查failed_chats及逐会话failed/boundary_skipped。

## 历史兜底补跑

后台补跑脚本 `scripts/run_backfill.sh` 默认从 `BACKFILL_START_DATE`（未设置时2026-01-01）
开始，以3天一批补到今天零点；进度保存在 `.summary_backfill.state`，成功后才移动，
失败会停止并保留当前日期，下一次从失败批次重试。它有独立锁，不与日常任务重复运行。
按环境修改日期后启动：

```bash
BACKFILL_START_DATE=2026-09-01 nohup bash scripts/run_backfill.sh > logs/summary_backfill_launcher.log 2>&1 < /dev/null &
```

补跑任务与日常任务可能同时占用vLLM，建议错开启动；日常任务优先，补跑失败可稍后重试。

历史补跑通过--background启用日常优先：每个chat_md5子任务之前检查日常锁，
每日任务运行/排队时每30秒等待检查。两者共用执行锁，不并行调用总结。
每日任务到来时，不强杀已在运行的历史聊天；等该聊天结束后先执行日常任务，
历史随后继续，因此让出粒度是一个聊天而不是整个3天批次。
必须通过run_daily.sh启动日常任务以设置日常锁。直接手动运行summarize_sessions.py不受此调度保护。
已启动的已启动的补跑进程不会热更新，需要等待结束或安全停止旧进程后再启动新版，进度沿用state。
# 单次调用试跑

默认保留两阶段流程。用 `SUMMARY_PIPELINE=single` 试验单次调用：只发送一次原始时间线，直接生成摘要、事实、动作和标签，仍执行去重、校验和证据定位。未增加并发，不改变模型服务配置。

```bash
SUMMARY_PIPELINE=single .venv/bin/python summarize_sessions.py \
  --start 2026-12-20T00:00:00+08:00 --end 2026-12-21T00:00:00+08:00 \
  --limit 10 > preview_single_10.jsonl
```

默认预览不写库。比较同一批消息的标签、摘要、`usage.duration_ms` 与 token 后再决定是否启用；单次调用不保证准确率或速度提升。生产启用可在 `.env` 配置 `SUMMARY_PIPELINE=single`，回退为 `two_stage`。旧成功记录仍会按 input_hash 跳过，不会因此全量重算；入库记录的 prompt_version 与 request_params_json 会标明单次流程。
### 减少无效分析

设置 `SUMMARY_CUSTOMER_CONTENT_ONLY=1`，跳过身份明确且只有员工通知或客户简单确认的会话；有实质客户发言时仍分析整组（包括员工回复），身份不明时保留分析。默认关闭，不删除旧记录；关闭可恢复覆盖。该筛选按本次读取的分组判断，不跨未读取的历史追溯客户问题。

每轮日志包含 `inactive_skipped`、`unchanged_skipped` 和 `processed`，分别代表缺少实质客户发言、已成功且输入未变、实际处理数。单次模式每个列表最多4项（待办3项），每项优先1条证据，证据时间由程序匹配原文补齐。需要完整细粒度覆盖时请保留两阶段流程对比。
### 精简消息ID模式测速

`SUMMARY_PIPELINE=compact` 为实验模式：短摘要、标签和待办引用消息ID，由程序恢复原始消息全文证据、身份和时间；不生成独立facts（保持空数组）。消息ID存在不代表语义一定正确，仍需人工核对。默认流程不变，不改表。

先暂停text_summary日常和历史任务（保留vLLM服务），在服务器执行：

```bash
.venv/bin/python scripts/benchmark_compact.py --limit 10 --output benchmark_compact_10.jsonl
```

脚本只读数据库，固定最近10组已入库消息，对每组交错运行single与compact，共20次请求，不入库；需要本地模型接口可用。输出文件已存在则拒绝覆盖。比较elapsed_ms、usage.completion_tokens与result质量；elapsed_ms不包含预先读取数据库耗时。历史duration_ms只作参考，正式对比以本次相同原文两模式为准。脚本持有会话锁以避免正式总结并行，其他GPU项目仍可能影响测速。


### 数据库开销与性能日志

日常和历史任务现在复用 Python 进程、数据库连接；每个聊天仍独立获取执行锁，历史任务继续让日常任务优先。明细每批最多 200 条写入，汇总、删除旧明细、全部明细写入仍在同一个事务内，任何一批失败都会回滚。

日志新增以下事件（无需改表）：

- `candidate_scan`：首次筛选候选聊天的耗时。
- `performance`：每个聊天的 `read_ms`（读库）、`model_ms`（总结流程，含失败调用）、`write_ms`（写入及提交/回滚）、`other_ms`（上下文准备及其他开销）、`total_ms`；同时记录成功、失败、未变化和无客户内容的跳过数量。该事件写入 stderr，不混入预览 JSONL。
- `chat_done`：外层总耗时 `elapsed_ms`、等待锁 `wait_ms`、新建连接 `connect_ms`。外层时间包含上述阶段；不要把 `elapsed_ms` 与 `total_ms` 重复相加。

查看日志：

```bash
grep -E '"event": "(candidate_scan|performance|chat_done|chat_failed)"' "logs/summary_daily_$(date +%F).log" | tail -n 30
```

`model_ms` 包含程序的总结处理，不等于纯 GPU 计算时间。该优化不改变提示词、分组及时间字段写入方式；实际提速以服务器日志为准。


### 精简模式长度超限与补跑

精简模式独立使用 `COMPACT_MAX_TOKENS=2048`，不受通用 `LLM_MAX_TOKENS` 覆盖；非精简模式继续使用原额度。Schema 限制摘要和字符串长度，消息原文保持完整。仅当服务端返回 `finish_reason=length`，才以更少字段、`COMPACT_FALLBACK_MAX_TOKENS=1024`（不超过首轮额度）降级重试一次。降级保留摘要、最多两个场景和两个学习标签，其他业务数组为空，并标记 `output_scope_limited`，这些空数组不能解读为“原文没有相关信息”。输出仍被截断就停止该组，绝不把截断 JSON 入库。

两次调用的 token 和耗时合计写入运行信息，分次用量在 `usage_json` 中保留。失败日志也输出耗时、finish_reason 和分次用量；网络/解析/校验错误不会触发长度降级。

写入模式失败会追加到本地 `logs/summary_retry.jsonl`（可用 `SUMMARY_RETRY_FILE` 改路径），记录会话ID、输入哈希、查询窗口、anchor 和失败用量，不保存原文。两次都长度超限的相同输入默认冷却24小时（`SUMMARY_FAILURE_COOLDOWN_HOURS`），期间计为 `retry_deferred`，变更后的输入不受旧失败影响。补跑成功会在队列追加 resolved 状态。冷却只避免短时间反复占用模型，不代表永久放弃；本地队列须保留。

列出最多10个待补跑聊天对象（不调用模型、不写库）：

```bash
.venv/bin/python scripts/retry_failed.py --limit 10
```

手动补跑（忽略冷却，仍使用有界重试；等待日常任务结束后执行）：

```bash
.venv/bin/python scripts/retry_failed.py --limit 10 --write
```

直接指定原聊天窗口也可用 `summarize_sessions.py ... --write --retry-failed`。补跑以聊天为单位，成功且输入未变的已入库会话会跳过。没有另外自动启动补跑守护进程；24小时后常规任务仍可重试，已经离开常规回看窗口的失败由上述命令补跑。
