#!/bin/bash
set -eu
cd "$(dirname "$(realpath "$0")")/../.."
exec /usr/bin/python3 -EsBu fast_rua_c6/rua5g/demo.py "$@"
