#!/usr/bin/env bash
# Called by ./server.sh bash rua/accelerate/serve_vllm_9b_dflash.sh on the H100 host.
set -euo pipefail
umask 077
: "${VLLM_API_KEY:?Set an API key for this run}"
cd "$(dirname "$0")"
unset PYTHONPATH CPATH LD_LIBRARY_PATH LIBRARY_PATH VIRTUAL_ENV
export VIRTUAL_ENV="$PWD/runtime"
export CUDA_HOME="$VIRTUAL_ENV/lib/python3.12/site-packages/nvidia/cu13"
export PATH="$VIRTUAL_ENV/bin:$CUDA_HOME/bin:$PATH"
export LD_LIBRARY_PATH="$CUDA_HOME/lib" LIBRARY_PATH="$CUDA_HOME/lib" CPATH="$CUDA_HOME/include"
export VLLM_CACHE_ROOT="$PWD/cache/vllm" VLLM_CONFIG_ROOT="$PWD/cache/config"
export TRITON_CACHE_DIR="$PWD/cache/triton" TORCHINDUCTOR_CACHE_DIR="$PWD/cache/inductor"
export FLASHINFER_WORKSPACE_BASE="$PWD/cache/flashinfer" CUDA_CACHE_PATH="$PWD/cache/cuda"
export VLLM_NO_USAGE_STATS=1 DO_NOT_TRACK=1 HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1
export TORCHINDUCTOR_COMPILE_THREADS=4 MAX_JOBS=4 OMP_NUM_THREADS=4
export CUDA_VISIBLE_DEVICES=1 TP_SIZE=1 GPU_MEM_UTIL=0.40
export PYTHON_BIN="$VIRTUAL_ENV/bin/python" MODEL_PATH="$(realpath ../model9b)"
export HOST=127.0.0.1 PORT="${PORT:-18727}" SERVED_NAME=fast-rua-qwen9b
export SPEC_METHOD=dflash DRAFT_MODEL="$PWD/draft9b" NUM_SPECULATIVE_TOKENS=15 MAX_NEW_TOKENS=1024
export MAX_MODEL_LEN=24576 MAX_NUM_SEQS=1 MAX_NUM_BATCHED_TOKENS=4096 MAX_IMAGES=8
export TEMPERATURE=0 TOP_P=1 ENABLE_THINKING=false
test -f "$MODEL_PATH/model.safetensors"
test -f "$DRAFT_MODEL/model.safetensors"
test -f "$DRAFT_MODEL/hf-verified"
echo $$ > server.pid
exec bash serving/serve_vllm.sh --seed 42 --enable-prompt-tokens-details
