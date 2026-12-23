#!/bin/bash
set -eu
cd "$(dirname "$0")"
export HOME="$PWD" XDG_CACHE_HOME="$PWD/cache" TMPDIR="$PWD" __GL_SHADER_DISK_CACHE=0 __EGL_VENDOR_LIBRARY_FILENAMES=/usr/share/glvnd/egl_vendor.d/10_nvidia.json OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
/home/kong/miniconda3/envs/lerobot/bin/python -B  -u prep.py >meta.log 2>&1 &
a=$!
/home/kong/miniconda3/envs/myenv/bin/python -B  -u encode.py >encode.log 2>&1 &
b=$!
wait "$b"; wait "$a"
