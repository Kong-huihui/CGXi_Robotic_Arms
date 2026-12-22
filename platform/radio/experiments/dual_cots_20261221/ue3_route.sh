#!/bin/bash
# 5060 Ti. Supply only the UE3 IPv4 confirmed on this modem and in the live SMF.
set -euo pipefail
[[ $EUID -eq 0 && ${1:-} =~ ^10\.45\.0\.([0-9]{1,3})$ ]] || exit 2
(( 10#${BASH_REMATCH[1]} >= 2 && 10#${BASH_REMATCH[1]} < 255 )) || exit 2
addr=$1
devs=()
for n in /sys/class/net/*;do
  [[ $(basename "$(readlink -f "$n/device/driver")") == cdc_ether ]] || continue
  [[ $(cat "$n/device/../idVendor") == 2c7c && $(cat "$n/device/../idProduct") == 0900 ]] || continue
  udevadm info -q property "$n"|grep -qx NM_UNMANAGED=1 || exit 3
  devs+=("${n##*/}")
done
[[ ${#devs[@]} == 1 ]] || exit 4
dev=${devs[0]}
g=10.45.0.1
prev=$(ip -o -4 addr show dev "$dev"|awk '{print $4}')
r=$(ip -4 route show exact "$g/32")
[[ -z $r || " $r " == *" dev $dev "* ]] || exit 5
[[ -z $prev || $prev == "$addr/32" || ( $prev == "${2:-}/32" && $prev =~ ^10\.45\.0\.[0-9]{1,3}/32$ ) ]] || exit 6
ip link set dev "$dev" up
if [[ $prev != "$addr/32" ]];then ip addr add "$addr/32" dev "$dev";fi
ip -4 route replace "$g/32" dev "$dev" src "$addr" scope link
if [[ -n $prev && $prev != "$addr/32" ]];then ip addr del "$prev" dev "$dev";fi
ip route get "$g" from "$addr"
ip route show default
ping -I "$addr" -W 2 -c 4 -i 0.25 "$g"
