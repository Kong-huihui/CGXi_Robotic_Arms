set -eu
ROOT="$HOME/fix_oran/hardware_migration_20261113"
case "$USER" in yuzhuo) ROLE=gnb; TARGET=nr-softmodem;; kong) ROLE=ue; TARGET=nr-uesoftmodem;; *) exit 1;; esac
export PKG_CONFIG_PATH="$ROOT/deps/lib/pkgconfig"
export LD_LIBRARY_PATH="$ROOT/deps/lib"
cmake -S "$ROOT/ran" -B "$ROOT/ran/build-dpdkrf" -G Ninja \
 -DCMAKE_BUILD_TYPE=Release -DOAI_DPDKRF=ON -DOAI_USRP=OFF -DNRUE_RX_TO_TX_SLOTS=3 \
 -DE2_AGENT=OFF -DENABLE_TESTS=OFF -DASN1C_EXEC=/opt/asn1c/bin/asn1c \
 -DASN1C_EXEC_PATH=/opt/asn1c/bin/asn1c -DCPM_SOURCE_CACHE="$HOME/.cache/cpm" \
 -DDPDKRF_LIBRARY="$ROOT/deps/lib/libdpdkrf.so" \
 > "$ROOT/evidence/oai-configure.log" 2>&1
cmake --build "$ROOT/ran/build-dpdkrf" --target "$TARGET" oai_dpdkrfdevif dfts ldpc ldpc_orig params_libconfig -j4 \
 > "$ROOT/evidence/oai-build.log" 2>&1
echo "OAI_BUILD_OK $ROLE"
