#!/bin/bash
# Manual lab start only. The supervisor restores CPU settings at timeout.
set -euo pipefail
cd "$HOME/fix_oran/hardware_migration_20261113"
if pgrep -x nr-softmodem >/dev/null;then echo "Existing gNB, no change";exit 2;fi
case_id="dual_cots_$(date +%Y%m%d_%H%M%S)"
echo "Run $case_id"
sudo python3 scripts/radio_session.py gnb "$case_id" --seconds 1800 \
  --security nea2 --driver rebuilt --rf-plan n78-100mhz-inband-20261114 \
  --packet-lead 64 --tx-backoff 26 --dl-min-mcs 0 --dl-max-mcs 17 \
  --so101-ul-mcs-range --so101-control-al4 --so101-idle-frame --so101-two-al8 \
  --ul-lower-band-only --gnb-ul-outcome-diag --gnb-rx-digital-shift 3 \
  --tdd-profile dl5ul4 --pdcp-reordering-ms 100 --min-rxtxtime 8 \
  --burst-tx --mac-rate-diag --harq-link-diag --harq-link-stride 31 \
  --dpdk-haswell --rx-burst-limit 64 --verify-gnb-rx-burst --siso-copy-mode both \
  --gnb-rlc-poll-stage rlc-poll-highest-v2-ul-dci-budget01 --gnb-rlc-poll-highest \
  --force-dl-64qam --force-ul-64qam --cots-pusch-snr-x10 160 --oai-timing --cots-dual-profile robots
