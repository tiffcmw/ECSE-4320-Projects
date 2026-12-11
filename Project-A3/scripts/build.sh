#!/bin/bash
# Build the benchmark and the tests. `build.sh san` also builds the AddressSanitizer + UBSan tests.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p build
CC=${CC:-clang}
BASE="-std=c11 -D_DARWIN_C_SOURCE -O3 -mcpu=native -Wall -Wextra -Isrc"
$CC $BASE tests/test_filters.c src/filters.c -lm -o build/test_filters
if [ -f src/bench.c ]; then $CC $BASE src/bench.c src/filters.c -lm -o build/bench; fi
if [ "${1:-}" = san ]; then
  $CC $BASE -O1 -g -fsanitize=address,undefined -fno-sanitize-recover=all tests/test_filters.c src/filters.c -lm -o build/test_asan
fi
