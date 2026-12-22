#!/usr/bin/env bash
# Snapshot an existing LeRobot environment and its editable installation locally.
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")"
base="${LEROBOT_ENV:-$HOME/miniconda3/envs/lerobot}"
src="$(cat "$base"/lib/python3.10/site-packages/__editable__.lerobot-0.3.4.pth)"
test -e "$src/lerobot/policies/act/modeling_act.py"
test ! -e .env
mkdir -p work/torch/hub/checkpoints output
cp -a --reflink=auto "$base" .env
cp -a "$src/lerobot" .env/lib/python3.10/site-packages/lerobot
# Keep the copied environment independent of the editable checkout.
mv .env/lib/python3.10/site-packages/__editable__.lerobot-0.3.4.pth .env/original_editable_path.txt
cp "$HOME/.cache/torch/hub/checkpoints/resnet18-f37072fd.pth" work/torch/hub/checkpoints/
echo "f37072fd47e89c5e827621c5baffa7500819f7896bbacec160b1a16c560e07ec  work/torch/hub/checkpoints/resnet18-f37072fd.pth" | sha256sum -c -
git -C "$src" rev-parse HEAD > output/lerobot_revision.txt
