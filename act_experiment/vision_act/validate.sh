#!/usr/bin/env bash
# Match the original headless test groupings so that the renderer starts in the same state.
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")"
mkdir -p work
./run.sh evaluate >work/evaluate.log 2>&1 &
metrics=$!
for cases in 25 16,17 18,19; do
    log="work/test-$cases.log"
    ./run.sh test "$cases" >"$log" 2>&1 || { tail -25 "$log"; exit 1; }
    grep -q '^COMPLETE test' "$log"
    grep '^RESULT' "$log"
done
wait "$metrics"
./run.sh report
