#!/usr/bin/env bash
set -euo pipefail

wait_for_tcp() {
  local host="$1"
  local port="$2"
  local timeout="${3:-60}"
  local start
  start="$(date +%s)"

  while ! (echo >"/dev/tcp/${host}/${port}") >/dev/null 2>&1; do
    if [ "$(( $(date +%s) - start ))" -ge "$timeout" ]; then
      echo "Timed out waiting for ${host}:${port}" >&2
      return 1
    fi
    sleep 1
  done
}

find_config_source() {
  for dir in /usr/local/etc/open5gs /etc/open5gs /opt/open5gs/etc/open5gs; do
    if [ -f "${dir}/amf.yaml" ]; then
      echo "$dir"
      return 0
    fi
  done
  echo "Cannot find installed Open5GS config directory" >&2
  return 1
}

render_template_configs() {
  local template_dir="$1"
  local output_dir="$2"
  local sysconfdir="/usr/local/etc"
  local localstatedir="/usr/local/var"
  local template
  local output

  if [ -d /opt/open5gs/etc/open5gs ]; then
    sysconfdir="/opt/open5gs/etc"
  fi
  if [ -d /opt/open5gs/var ]; then
    localstatedir="/opt/open5gs/var"
  fi

  for template in "${template_dir}"/*.yaml.in; do
    output="${output_dir}/$(basename "${template%.in}")"
    sed \
      -e "s|@sysconfdir@|${sysconfdir}|g" \
      -e "s|@localstatedir@|${localstatedir}|g" \
      "$template" > "$output"
  done
}

patch_amf_slice() {
  local file="$1"
  awk '
    /^  plmn_support:/ { in_plmn = 1 }
    /^  security:/ { in_plmn = 0 }
    in_plmn && /^        - sst: 1$/ {
      print
      print "          sd: 000001"
      next
    }
    { print }
  ' "$file" >"${file}.tmp"
  mv "${file}.tmp" "$file"
}

patch_nssf_slice() {
  local file="$1"
  awk '
    /^################################################################################/ { in_client = 0 }
    /^    client:/ { in_client = 1 }
    in_client && /^            sst: 1$/ {
      print
      print "            sd: 000001"
      next
    }
    { print }
  ' "$file" >"${file}.tmp"
  mv "${file}.tmp" "$file"
}

patch_smf_info() {
  local file="$1"
  awk '
    /^  freeDiameter:/ && !done {
      print "  info:"
      print "    - s_nssai:"
      print "        - sst: 1"
      print "          sd: 000001"
      print "          dnn:"
      print "            - internet"
      done = 1
    }
    { print }
  ' "$file" >"${file}.tmp"
  mv "${file}.tmp" "$file"
}

start_nf() {
  local name="$1"
  local binary="/usr/local/bin/open5gs-${name}d"
  local config="/etc/oranlab/open5gs/${name}.yaml"

  if [ ! -x "$binary" ]; then
    binary="/usr/bin/open5gs-${name}d"
  fi
  if [ ! -x "$binary" ]; then
    binary="/opt/open5gs/bin/open5gs-${name}d"
  fi
  if [ ! -x "$binary" ]; then
    echo "Cannot find binary for ${name}" >&2
    return 1
  fi

  "$binary" -c "$config" -D
}

wait_for_tcp 127.0.0.1 27017 90

if [ -x /root/setup.sh ]; then
  /root/setup.sh
else
  if grep -q '^ *ogstun:' /proc/net/dev; then
    echo "Using existing host ogstun interface"
  else
    ip tuntap add name ogstun mode tun
    ip addr add 10.45.0.1/16 dev ogstun
    ip addr add 2001:db8:cafe::1/48 dev ogstun
    ip link set ogstun up
  fi
fi

rm -rf /etc/oranlab/open5gs
mkdir -p /etc/oranlab/open5gs

if [ -f /opt/oranlab-open5gs-configs/amf.yaml.in ]; then
  render_template_configs /opt/oranlab-open5gs-configs /etc/oranlab/open5gs
else
  src="$(find_config_source)"
  cp -a "${src}/." /etc/oranlab/open5gs/
fi

sed -i \
  -e 's/mcc: 999/mcc: 001/g' \
  -e 's/mnc: 70/mnc: 01/g' \
  /etc/oranlab/open5gs/amf.yaml \
  /etc/oranlab/open5gs/nrf.yaml

patch_amf_slice /etc/oranlab/open5gs/amf.yaml
patch_nssf_slice /etc/oranlab/open5gs/nssf.yaml
patch_smf_info /etc/oranlab/open5gs/smf.yaml
sed -i '/^  freeDiameter:/d' /etc/oranlab/open5gs/smf.yaml

for nf in nrf scp udr udm ausf pcf bsf nssf smf upf amf; do
  start_nf "$nf"
  sleep 0.5
done

tail -F /usr/local/var/log/open5gs/*.log /var/log/open5gs/*.log /opt/open5gs/var/log/open5gs/*.log 2>/dev/null
