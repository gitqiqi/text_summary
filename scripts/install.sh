#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
[[ "$(uname -s)" == Linux ]] || { echo 'vLLM 服务请在 Linux GPU 服务器安装'; exit 1; }
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip freeze > requirements.installed.txt
echo '依赖已安装，实际版本记录在 requirements.installed.txt。首次运行请复制 .env.example 为 .env。'
