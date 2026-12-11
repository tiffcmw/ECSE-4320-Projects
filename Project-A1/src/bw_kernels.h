// Bandwidth kernels. Header-only so tests/ checks exactly what bw.c times.
//
// Round 2 (2026-12-11). The first kernels were limited by their own arithmetic
// when data sat in cache: read_seq fed 4 accumulator chains with 2 additions
// each per 128 B, and read_rand called a random number generator per access.
// Both reads here load every 16 B of each 128 B line exactly once per pass, in
// sequential or pseudo-random line order, so they move the same bytes and must
// return the same XOR. Accumulation is one XOR per chain per 256 B, which keeps
// the dependency chains off the critical path.
#pragma once
#include "harness.h"
#include <arm_neon.h>

#define LINE_BYTES 128

static inline void load_line(const uint8_t *p, uint64x2_t v[8]) {
    __asm__ volatile("ldp %q0, %q1, [%8]\n ldp %q2, %q3, [%8, #32]\n"
                     "ldp %q4, %q5, [%8, #64]\n ldp %q6, %q7, [%8, #96]\n"
                     : "=w"(v[0]), "=w"(v[1]), "=w"(v[2]), "=w"(v[3]), "=w"(v[4]), "=w"(v[5]), "=w"(v[6]), "=w"(v[7])
                     : "r"(p) : "memory");
}

static inline uint64_t fold8(const uint64x2_t a[8]) {
    uint64x2_t t = veorq_u64(veorq_u64(veorq_u64(a[0], a[1]), veorq_u64(a[2], a[3])),
                             veorq_u64(veorq_u64(a[4], a[5]), veorq_u64(a[6], a[7])));
    return vgetq_lane_u64(t, 0) ^ vgetq_lane_u64(t, 1);
}

// Sequential line order. nlines must be even.
static __attribute__((noinline)) uint64_t read_seq(const uint8_t *buf, size_t nlines) {
    uint64x2_t a[8], x[8], y[8];
    for (int k = 0; k < 8; k++) a[k] = vdupq_n_u64(0);
    for (size_t i = 0; i + 2 <= nlines; i += 2) {
        load_line(buf + i * LINE_BYTES, x);
        load_line(buf + (i + 1) * LINE_BYTES, y);
#pragma clang loop unroll(full)
        for (int k = 0; k < 8; k++) a[k] = veorq_u64(a[k], veorq_u64(x[k], y[k]));
    }
    return fold8(a);
}

// Pseudo-random line order. nlines must be a power of two >= 8. Two independent
// full-period LCGs (c odd, a = 1 mod 4) each permute one half of the buffer, so
// every line is read exactly once; addresses never depend on loaded data.
static __attribute__((noinline)) uint64_t read_rand(const uint8_t *buf, size_t nlines) {
    uint64x2_t a[8], x[8], y[8];
    for (int k = 0; k < 8; k++) a[k] = vdupq_n_u64(0);
    size_t half = nlines / 2, mask = half - 1, i = 0, j = 0;
    for (size_t n = 0; n < half; n++) {
        load_line(buf + i * LINE_BYTES, x);
        load_line(buf + (half + j) * LINE_BYTES, y);
#pragma clang loop unroll(full)
        for (int k = 0; k < 8; k++) a[k] = veorq_u64(a[k], veorq_u64(x[k], y[k]));
        i = (i * 1664525 + 1013904223) & mask;
        j = (j * 22695477 + 12345) & mask;
    }
    return fold8(a);
}

static __attribute__((noinline)) void triad(double *restrict a, const double *restrict b, const double *restrict c,
                                            size_t n, double k) {
    for (size_t i = 0; i < n; i++) a[i] = b[i] + k * c[i];
}
