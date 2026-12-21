#!/usr/bin/env bash
set -euo pipefail
umask 077
R=/home/operator/CGxi
cd "$R"
tag=c6_nailong_20261218_4ep
ds=$R/datasets/c6_nailong_20261218/gr00t
export CUDA_VISIBLE_DEVICES=GPU-a283e90c-d2de-1dd2-6bab-ee2987ed3256
export TRITON_CACHE_DIR=$R/cache/triton TORCH_EXTENSIONS_DIR=$R/cache/torch_extensions
export TORCHINDUCTOR_CACHE_DIR=$R/cache/inductor NUMBA_CACHE_DIR=$R/cache/numba
export WANDB_DIR=$R/tmp TORCH_HOME=$R/cache/torch
export TOKENIZERS_PARALLELISM=false HF_DATASETS_OFFLINE=1
export C6_PARENT="$R/outputs/c6_nailong_20261217_4ep/checkpoint-16077"
exec 8>"$R/logs/$tag.lock"
flock -n 8
exec ./server.sh python -u -B "$R/logs/nailong_200.py" \
 --base-model-path "$R/models/GR00T-N1.7-3B" --dataset-path "$ds/data/train" \
 --modality-config-path "$ds/c6_config.py" --embodiment-tag NEW_EMBODIMENT \
 --num-gpus 1 --global-batch-size 16 --gradient-accumulation-steps 2 \
 --resume-from-checkpoint --max-steps 50016 --save-steps 4243 --save-total-limit 8 \
 --warmup-ratio 0.0 --dataloader-num-workers 2 --shard-size 512 \
 --learning-rate 0.0001 --output-dir "$R/outputs/$tag" --no-use-wandb
