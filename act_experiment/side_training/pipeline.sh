#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")"
mkdir -p tmp results
./run.sh collect 20,21,22,23,24 >tmp/collect.log 2>&1
grep -q '^COMPLETE collect' tmp/collect.log
./run.sh check >tmp/check.log 2>&1
./run.sh train >tmp/train.log 2>&1
grep -q '^SAVED ' tmp/train.log
./run.sh evaluate >tmp/evaluate.log 2>&1
./run.sh test 25 >tmp/test_side.log 2>&1
grep -q '^COMPLETE test' tmp/test_side.log
./run.sh test 16,17,18,19 >tmp/test_up.log 2>&1
grep -q '^COMPLETE test' tmp/test_up.log
./run.sh report
