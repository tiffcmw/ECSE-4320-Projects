#!/bin/bash
# Build the benchmark and tests. `build.sh san` also builds sanitizer variants of the tests.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p build
CC=${CC:-clang}
BASE="-std=c11 -D_DARWIN_C_SOURCE -O3 -mcpu=native -Wall -Wextra -Wno-unused-parameter -Isrc -Ibuild -DACCELERATE_NEW_LAPACK"
python3 scripts/gen_fma.py build/fma_gen.h
$CC $BASE -c src/kernels_simd.c -o build/kernels_simd.o
$CC $BASE -fno-vectorize -fno-slp-vectorize -c src/kernels_scalar.c -o build/kernels_scalar.o
$CC $BASE -c src/runtime.c -o build/runtime.o
OBJ="build/kernels_simd.o build/kernels_scalar.o build/runtime.o"
$CC $BASE src/bench.c $OBJ -framework Accelerate -lpthread -lm -o build/bench
$CC $BASE tests/test_kernels.c $OBJ -framework Accelerate -lpthread -lm -o build/test_kernels
if [ "${1:-}" = san ]; then
  SRC="tests/test_kernels.c src/kernels_simd.c src/kernels_scalar.c src/runtime.c"
  $CC $BASE -O1 -g -fsanitize=address,undefined $SRC -framework Accelerate -o build/test_asan
  $CC $BASE -O1 -g -fsanitize=thread $SRC -framework Accelerate -o build/test_tsan
fi
