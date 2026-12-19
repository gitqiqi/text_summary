#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ -f .env ]]; then
  set -a
  source .env
  set +a
fi
: "${MODEL_ID:=Qwen/Qwen3-8B-AWQ}"
: "${SERVED_MODEL_NAME:=qwen3-8b}"
: "${HOST:=127.0.0.1}"
: "${PORT:=18000}"
export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-0}"
export VLLM_USE_MODELSCOPE="${VLLM_USE_MODELSCOPE:-true}"
export MODELSCOPE_CACHE="${MODELSCOPE_CACHE:-$PWD/models}"
if [[ "$HOST" != 127.0.0.1 && "$HOST" != localhost && -z "${API_KEY:-}" ]]; then
  echo '非本机监听必须配置 API_KEY'; exit 1
fi
[[ -x .venv/bin/vllm ]] || { echo '请先运行 bash scripts/install.sh'; exit 1; }
args=(serve "$MODEL_ID" --served-model-name "$SERVED_MODEL_NAME"
  --host "$HOST" --port "$PORT" --dtype half
  --gpu-memory-utilization "${GPU_MEMORY_UTILIZATION:-0.45}"
  --max-model-len "${MAX_MODEL_LEN:-16384}"
  --max-num-seqs "${MAX_NUM_SEQS:-1}" --enforce-eager)
if [[ -n "${API_KEY:-}" ]]; then args+=(--api-key "$API_KEY"); fi
exec .venv/bin/vllm "${args[@]}"
