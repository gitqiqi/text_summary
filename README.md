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

## 数据库试跑（单表）

先手动创建 `bi.call_text_summary`（融合运行元数据后的字段），不需要 `bi.call_text_summary_run`。
批处理不再修改 bi.call_to_text，也不再支持 --init-schema。

```bash
.venv/bin/python -m pip install -r requirements-client.txt
.venv/bin/python summarize_db.py --start-date 2026-09-01 --limit 10
# 先验证预览，再写新表
.venv/bin/python summarize_db.py --start-date 2026-09-01 --limit 10 --write
```

.env保留模型配置，并追加原项目DB_HOLOGRES_*连接配置。
模型实际版本/量化/服务实例等审计配置见.env.example，不知道则留空；
可用 `.venv/bin/python -m pip show vllm` 确认已安装的引擎版本再填写。
默认API为18000端口，LLM_BASE_URL/LLM_API_KEY可覆盖。
总结与运行信息全部保存在call_text_summary，未知token是NULL。
预览不写任何数据库表。写入模式先保存running，再更新同一行的结果和状态；
请求失败保留已知usage与错误类型，不存可能包含敏感数据的异常全文。
进程被强制终止可能留下running记录，需要人工核查，不代表服务没有消耗token。
失败重跑覆盖同一来源和版本的上一尝试，不保留逐次历史；token仅表示最新尝试，不是累计消耗。
按来源ID+summary_version跳过已成功记录；修改提示词/模型配置后使用新的
--summary-version，否则旧结果不会自动重算。
本机文件锁不支持跨服务器互斥。目标库事务和写入仍需真实小批量验证。
标签/证据暂保留在result_json，尚未展开到标签/证据明细表。

## 提示词 v2

提示词文件：`prompts/education_summary_v2.txt`，抽样方法与限制见
`docs/sampling_100k.md`。输出已改为包含场景、状态、事实、明确动作和证据的JSON。
数据库试跑的 `call_summary_json` 保存整个对象，旧结果不会自动重算。
证据引文不在原文或标签非法会停止保存。v2尚未在服务器模型验证，请先运行预览。
新目标表设计见 `sql/001_summary_tables.sql`，目前未自动执行或接入。

## 多维标签 v3

新版增加学习情况、诉求限制、明确购买意向及服务跟进标签。
含义、统计口径和当前未实现项见 `docs/tag_dimensions.md`。
模型输出仍通过原文证据和声道校验，建议先预览，不直接批量写库。

## 会话上下文总结（推荐的新流程）

短语音应结合原始会话文字及其他语音。新版使用 `summarize_sessions.py`，
从 `book.we_chat_data` 还原消息，按ID关联语音转写，按会话和时间间隔汇总。
完整说明与试跑命令见 `docs/conversation_pipeline.md`，
两张新目标表DDL见 `sql/003_conversation_tables.sql`。
旧 `summarize_db.py` 不代表会话总结，不要用于会话级业务统计。
