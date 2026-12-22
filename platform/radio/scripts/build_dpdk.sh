set -eu
ROOT="$HOME/fix_oran/hardware_migration_20261113"
case "$USER" in yuzhuo) ROLE=gnb;; kong) ROLE=ue;; *) exit 1;; esac
if [ ! -d "$ROOT/dpdk-source" ]; then
 mkdir "$ROOT/dpdk-source"
 tar -xJf "$ROOT/backup/dpdk-source.tar.xz" -C "$ROOT/dpdk-source" --strip-components=1
fi
meson setup "$ROOT/build-dpdk" "$ROOT/dpdk-source" --prefix="$ROOT/deps" --libdir=lib \
 -Dmachine=default -Dexamples= -Dtests=false \
 > "$ROOT/evidence/dpdk-configure.log" 2>&1
ninja -C "$ROOT/build-dpdk" -j4 > "$ROOT/evidence/dpdk-build.log" 2>&1
ninja -C "$ROOT/build-dpdk" install > "$ROOT/evidence/dpdk-install.log" 2>&1
echo "DPDK_BUILD_OK $ROLE"
