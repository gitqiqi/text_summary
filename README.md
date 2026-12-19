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

## 数据库试跑（bi.call_to_text）

保持模型服务运行。在另一个终端安装客户端依赖：

```bash
.venv/bin/python -m pip install -r requirements-client.txt
```

在本项目 `.env` 末尾补上原 call_to_text 的数据库连接配置：
`DB_HOLOGRES_HOST`、`DB_HOLOGRES_PORT`、`DB_HOLOGRES_DATABASE`、
`DB_HOLOGRES_USER`、`DB_HOLOGRES_PASSWORD`。不要覆盖已有模型配置，也不要提交密钥。
API 默认使用 18000 端口，可用 `LLM_BASE_URL`、`LLM_API_KEY` 指定。

先预览，再写入：

```bash
.venv/bin/python summarize_db.py --start-date 2026-09-01 --limit 10
.venv/bin/python summarize_db.py --start-date 2026-09-01 --limit 10 --write --init-schema
```

预览会打印真实总结内容，请在受控终端查看。写入模式在原表新增
`call_summary_json`（JSON 文本，summary 字段保存总结）、`call_summary_model`、
`call_summary_time`。只处理日期下限之后有 all_channel_text 且尚未总结的记录。
按 id 逐条处理，每条成功立即提交；原文变化则跳过更新，不覆盖已有总结。
重复运行自动跳过成功记录。单条出错会打印 ID 并停止，修复后重跑；超过 6000 字不会截断。
本机文件锁阻止同目录重复运行，不支持多服务器并发部署此批处理。
账号需要 SELECT、UPDATE 权限；--init-schema 还需 ALTER 权限。
未在目标数据库实测 DDL 和写入；此入口用于小批量试跑，尚未针对百万条全量调优。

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
