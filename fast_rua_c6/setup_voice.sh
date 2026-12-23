#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p .isaacsim-local/voice
cd .isaacsim-local/voice
model=sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17
sha=7d1efa2138a65b0b488df37f8b89e3d91a60676e416f515b952358d83dfd347e
if ! echo "$sha  sense.tar.bz2" | sha256sum -c --status 2>/dev/null; then
    curl -fSL --retry 2 "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/$model.tar.bz2" -o sense.tar.bz2.part
    echo "$sha  sense.tar.bz2.part" | sha256sum -c -
    mv sense.tar.bz2.part sense.tar.bz2
fi
tar -xjf sense.tar.bz2
# Match the interpreter used by the desktop launcher even under Conda.
version=$(/usr/bin/python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')
TMPDIR="$PWD" python3 -m pip install --disable-pip-version-check --no-cache-dir \
    --target runtime --upgrade --only-binary=:all: --python-version "$version" \
    sherpa-onnx==1.12.40 numpy==2.2.6
/usr/bin/python3 -EsB -c 'import sys; sys.path.insert(0, "runtime"); import numpy, sherpa_onnx'
