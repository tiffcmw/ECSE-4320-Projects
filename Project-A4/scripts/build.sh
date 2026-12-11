#!/bin/bash
# Build the benchmark and the stress test. `build.sh all` also builds the sanitizer and bug builds.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p build
CC=${CC:-clang}
BASE="-std=c11 -D_DARWIN_C_SOURCE -O3 -mcpu=native -Wall -Wextra -Isrc"
SAN="-std=c11 -D_DARWIN_C_SOURCE -O1 -g -Wall -Wextra -Isrc"
$CC $BASE tests/stress.c src/htable.c -o build/stress
if [ -f src/bench.c ]; then $CC $BASE src/bench.c src/htable.c -o build/bench; fi
if [ "${1:-}" = all ]; then
  $CC $SAN -fsanitize=thread tests/stress.c src/htable.c -o build/stress_tsan
  $CC $SAN -fsanitize=address,undefined -fno-sanitize-recover=all tests/stress.c src/htable.c -o build/stress_asan
  for bug in STALE_BUCKET SIZE_RACE; do
    low=$(echo $bug | tr 'A-Z' 'a-z')
    $CC $BASE -DBUG_$bug tests/stress.c src/htable.c -o build/bug_$low
    $CC $SAN -DBUG_$bug -fsanitize=thread tests/stress.c src/htable.c -o build/bug_${low}_tsan
  done
fi
