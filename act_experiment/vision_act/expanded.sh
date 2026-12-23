#!/usr/bin/env bash
# Run after the 21-demonstration reference. Each process owns a separate Kit runtime.
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")"
mkdir -p work
if [[ ! -f expanded/weights.sha256 ]]; then
    for id in {26..37}; do
        if [[ ! -f "data/episode_$id/episode.json" ]]; then
            ./run.sh collect >work/collect-check.log 2>&1 || { tail -12 work/collect-check.log; exit 1; }
            break
        fi
    done
    ./run.sh --expanded train >work/expanded-train.log 2>&1 || { tail -12 work/expanded-train.log; exit 1; }
fi
./run.sh --expanded evaluate >work/expanded-evaluate.log 2>&1
./run.sh --expanded generalize >work/expanded-heldout.log 2>&1 &
extra=$!
for cases in 25 16,17 18,19; do
    log="work/expanded-test-$cases.log"
    ./run.sh --expanded test "$cases" >"$log" 2>&1 || { tail -12 "$log"; exit 1; }
    grep -q '^COMPLETE test' "$log"
    grep '^RESULT' "$log"
done
wait "$extra" || { tail -12 work/expanded-heldout.log; exit 1; }
grep -q '^COMPLETE generalize' work/expanded-heldout.log
./run.sh --expanded report
