#!/usr/bin/env bash
set -euo pipefail

run_root() {
  if [ "$(id -u)" -eq 0 ]; then
    "$@"
  else
    sudo "$@"
  fi
}

run_root sysctl -w net.ipv4.ip_forward=1 >/dev/null

if ! ip link show ogstun >/dev/null 2>&1; then
  run_root ip tuntap add name ogstun mode tun
fi

if ! ip -4 addr show dev ogstun | grep -q '10\.45\.0\.1/16'; then
  run_root ip addr add 10.45.0.1/16 dev ogstun
fi

if ! ip -6 addr show dev ogstun | grep -q '2001:db8:cafe::1/48'; then
  run_root ip addr add 2001:db8:cafe::1/48 dev ogstun
fi

run_root ip link set ogstun up

if ! run_root iptables -t nat -C POSTROUTING -s 10.45.0.0/16 ! -o ogstun -j MASQUERADE 2>/dev/null; then
  run_root iptables -t nat -A POSTROUTING -s 10.45.0.0/16 ! -o ogstun -j MASQUERADE
fi

if ! run_root iptables -C FORWARD -i ogstun -s 10.45.0.0/16 -j ACCEPT 2>/dev/null; then
  run_root iptables -I FORWARD 1 -i ogstun -s 10.45.0.0/16 -j ACCEPT
fi

if ! run_root iptables -C FORWARD -o ogstun -d 10.45.0.0/16 -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT 2>/dev/null; then
  run_root iptables -I FORWARD 1 -o ogstun -d 10.45.0.0/16 -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT
fi

run_root iptables -t nat -S POSTROUTING | grep -- '-s 10.45.0.0/16'
run_root iptables -S FORWARD | grep -- '10.45.0.0/16'
