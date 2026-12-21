#!/usr/bin/env bash
set -euo pipefail
umask 077
cd /home/operator/CGxi
[[ $(pwd -P) = /home/operator/CGxi ]]
export ACT_DIR="$PWD/act/c6_act_real30_20261218"
export ACT_DATA="$PWD/datasets/c6_act_real30_20261218"
export ACT_OUT="$PWD/outputs/c6_act_real30_20261218"
export TORCH_HOME="$ACT_DIR/torch" MPLCONFIGDIR="$ACT_DIR/mpl"
export TRITON_CACHE_DIR="$PWD/cache/triton" TORCH_EXTENSIONS_DIR="$PWD/cache/torch_extensions"
export TORCHINDUCTOR_CACHE_DIR="$PWD/cache/inductor" NUMBA_CACHE_DIR="$PWD/cache/numba"
export TOKENIZERS_PARALLELISM=false HF_DATASETS_OFFLINE=1 WANDB_DIR="$PWD/tmp"
export CUDA_VISIBLE_DEVICES=GPU-a283e90c-d2de-1dd2-6bab-ee2987ed3256
exec ./server.sh env PYTHONPATH="$ACT_DIR/lib:$ACT_DIR:$PWD/Isaac-GR00T" python -Bu "$ACT_DIR/$@"
