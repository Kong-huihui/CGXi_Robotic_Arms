#!/bin/bash
# Additional local end-of-speech detector for the USB console.
set -euo pipefail
cd "$(dirname "$(realpath "$0")")/../.."
mkdir -p .isaacsim-local/voice
cd .isaacsim-local/voice
sha=9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6
if echo "$sha  silero_vad.onnx" | sha256sum -c --status 2>/dev/null; then exit 0; fi
tmp=$(mktemp ./silero.XXXXXX)
trap 'rm -f "$tmp"' EXIT
curl --fail --location --retry 2 https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx -o "$tmp"
echo "$sha  $tmp" | sha256sum -c -
mv -f "$tmp" silero_vad.onnx
