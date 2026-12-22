#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

run_root() {
  if [ "$(id -u)" -eq 0 ]; then
    "$@"
  else
    sudo "$@"
  fi
}

echo "== docker compose ps =="
docker compose ps

echo
echo "== AMF NGAP SCTP listener =="
ss -lpn -A sctp | grep '127.0.0.5:38412'

echo
echo "== UPF N3 GTP-U listener =="
ss -lunp | grep '127.0.0.7:2152'

echo
echo "== WebUI listener =="
ss -ltnp | grep ':9999'

echo
echo "== Subscribers =="
docker compose exec -T mongodb mongosh --quiet open5gs --eval '
const imsis = ["REPLACE_SIM_1_IMSI", "REPLACE_SIM_2_IMSI"]
const subscribers = db.subscribers.find(
  { imsi: { $in: imsis } },
  {
    _id: 0,
    imsi: 1,
    "security.k": 1,
    "security.opc": 1,
    "security.amf": 1,
    "security.sqn": 1,
    "slice.sst": 1,
    "slice.sd": 1,
    "slice.session.name": 1
  }
).sort({ imsi: 1 }).toArray()
printjson(subscribers)
if (subscribers.length !== imsis.length) {
  throw new Error(`expected ${imsis.length} subscribers, found ${subscribers.length}`)
}
'

echo
echo "== NAT =="
sysctl net.ipv4.ip_forward
run_root iptables -t nat -S POSTROUTING | grep -- '-s 10.45.0.0/16'
run_root iptables -S FORWARD | grep -- '-s 10.45.0.0/16 -i ogstun -j ACCEPT'
run_root iptables -S FORWARD | grep -- '-d 10.45.0.0/16 -o ogstun -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT'
