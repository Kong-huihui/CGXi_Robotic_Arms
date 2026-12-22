#!/bin/sh
# Isolated DPDK 20.11.10 build. No install into system/current deps; never runs RF.
# Run separately on gNB and UE as their ordinary account. Root coordinates idle RF.
set -eu
case "$(id -un)" in
  yuzhuo) TASK_ROLE=gnb; TASK_ROOT=/home/yuzhuo/fix_oran/hardware_migration_20261113 ;;
  kong) TASK_ROLE=ue; TASK_ROOT=/home/kong/fix_oran/hardware_migration_20261113 ;;
  *) printf '%s\n' 'Unexpected user' >&2; exit 2 ;;
esac
TASK_HELPER_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
test -f "$TASK_HELPER_DIR/validate_dpdk_haswell.py"
TASK_SOURCE="$TASK_ROOT/dpdk-source"
TASK_BUILD="$TASK_ROOT/build-dpdk-haswell"
TASK_PREFIX="$TASK_ROOT/deps-haswell"
TASK_LOG="$TASK_ROOT/private/dpdk-haswell-build"
test "$(cat "$TASK_SOURCE/VERSION")" = 20.11.10
if pgrep -x nr-softmodem >/dev/null || pgrep -x nr-uesoftmodem >/dev/null; then
  printf '%s\n' 'Stop owned RF session before compiling this comparison' >&2; exit 3
fi
test ! -e "$TASK_BUILD"
test ! -e "$TASK_PREFIX"
mkdir -m 700 "$TASK_LOG"
# DPDK config/meson.build appends its own -march after user c_args. Both are Haswell.
# No -march=native; NO global AVX512. Some PMDs contain separately dispatched
# AVX512 object variants; runtime width256 plus CPU flags gate them.
# The companion validator pins the reviewed source/dispatch hashes.
CFLAGS='-march=haswell -mno-avx512f' CXXFLAGS='-march=haswell -mno-avx512f' \
  meson setup "$TASK_BUILD" "$TASK_SOURCE" --prefix="$TASK_PREFIX" --libdir=lib \
  -Dmachine=haswell -Dexamples= -Dtests=false > "$TASK_LOG/configure.log" 2>&1
nice -n 10 ninja -C "$TASK_BUILD" -j2 > "$TASK_LOG/build.log" 2>&1
ninja -C "$TASK_BUILD" install > "$TASK_LOG/install.log" 2>&1
python3 "$TASK_HELPER_DIR/validate_dpdk_haswell.py" "$TASK_ROLE"
