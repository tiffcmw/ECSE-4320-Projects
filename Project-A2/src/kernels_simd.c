// NEON kernels. Built with -O3 -mcpu=native.
#include "kernels.h"
#include <arm_neon.h>
#include <string.h>

size_t gemm_bpack_floats(int n, int k, int nr) { return (size_t)n * (size_t)((k + nr - 1) / nr) * nr; }

// Layout: for each panel of nr columns, all n rows, nr floats per row (zero padded).
void gemm_pack_b(const GemmPlan *p, const float *B, int first_panel, int last_panel) {
    int n = p->n, k = p->k, nr = p->nr;
    for (int pj = first_panel; pj < last_panel; pj++) {
        float *dst = p->bpack + (size_t)pj * n * nr;
        int j0 = pj * nr, w = (k - j0 < nr) ? k - j0 : nr;
        for (int i = 0; i < n; i++, dst += nr) {
            memcpy(dst, B + (size_t)i * k + j0, (size_t)w * sizeof(float));
            if (w < nr) memset(dst + w, 0, (size_t)(nr - w) * sizeof(float));
        }
    }
}

// a: mr values per step (column of the packed row block); b: 16 values per step.
#define ROW(r, vec, lane)                                   \
    c##r##0 = vfmaq_laneq_f32(c##r##0, b0, vec, lane);      \
    c##r##1 = vfmaq_laneq_f32(c##r##1, b1, vec, lane);      \
    c##r##2 = vfmaq_laneq_f32(c##r##2, b2, vec, lane);      \
    c##r##3 = vfmaq_laneq_f32(c##r##3, b3, vec, lane);
#define LOAD_ROW(r)                                                                   \
    float32x4_t c##r##0 = vld1q_f32(C + (r) * ldc), c##r##1 = vld1q_f32(C + (r) * ldc + 4), \
                c##r##2 = vld1q_f32(C + (r) * ldc + 8), c##r##3 = vld1q_f32(C + (r) * ldc + 12);
#define STORE_ROW(r)                                                        \
    vst1q_f32(C + (r) * ldc, c##r##0); vst1q_f32(C + (r) * ldc + 4, c##r##1); \
    vst1q_f32(C + (r) * ldc + 8, c##r##2); vst1q_f32(C + (r) * ldc + 12, c##r##3);

static inline void micro_6x16(int kc, const float *a, const float *b, float *C, size_t ldc) {
    LOAD_ROW(0) LOAD_ROW(1) LOAD_ROW(2) LOAD_ROW(3) LOAD_ROW(4) LOAD_ROW(5)
    for (int p = 0; p < kc; p++, a += 6, b += 16) {
        float32x4_t a0 = vld1q_f32(a);
        float32x4_t a1 = vcombine_f32(vld1_f32(a + 4), vdup_n_f32(0.f));
        float32x4_t b0 = vld1q_f32(b), b1 = vld1q_f32(b + 4), b2 = vld1q_f32(b + 8), b3 = vld1q_f32(b + 12);
        ROW(0, a0, 0) ROW(1, a0, 1) ROW(2, a0, 2) ROW(3, a0, 3) ROW(4, a1, 0) ROW(5, a1, 1)
    }
    STORE_ROW(0) STORE_ROW(1) STORE_ROW(2) STORE_ROW(3) STORE_ROW(4) STORE_ROW(5)
}

void gemm_rows_simd(const GemmPlan *p, const float *A, float *C, int r0, int r1, float *apack) {
    const int mr = SIMD_MR, nr = SIMD_NR, n = p->n, k = p->k, rows = r1 - r0;
    memset(C + (size_t)r0 * k, 0, (size_t)rows * k * sizeof(float));
    for (int pc = 0; pc < n; pc += p->kc) {
        int kc = (n - pc < p->kc) ? n - pc : p->kc;
        float *ap = apack;  // panels of mr rows, column by column
        for (int ir = 0; ir < rows; ir += mr) {
            int h = (rows - ir < mr) ? rows - ir : mr;
            for (int q = 0; q < kc; q++)
                for (int i = 0; i < mr; i++) *ap++ = (i < h) ? A[(size_t)(r0 + ir + i) * n + pc + q] : 0.f;
        }
        for (int j = 0; j < k; j += nr) {
            const float *bp = p->bpack + (size_t)(j / nr) * n * nr + (size_t)pc * nr;
            int w = (k - j < nr) ? k - j : nr;
            for (int ir = 0; ir < rows; ir += mr) {
                int h = (rows - ir < mr) ? rows - ir : mr;
                float *c = C + (size_t)(r0 + ir) * k + j;
                const float *a = apack + (size_t)(ir / mr) * mr * kc;
                if (h == mr && w == nr) {
                    micro_6x16(kc, a, bp, c, (size_t)k);
                } else {  // edge tile: compute into a scratch tile, add the valid part
                    float tmp[SIMD_MR * SIMD_NR] = {0};
                    micro_6x16(kc, a, bp, tmp, SIMD_NR);
                    for (int i = 0; i < h; i++)
                        for (int x = 0; x < w; x++) c[(size_t)i * k + x] += tmp[i * SIMD_NR + x];
                }
            }
        }
    }
}

void gemv_rows_simd(int n, const float *A, const float *x, float *y, int r0, int r1) {
    for (int i = r0; i < r1; i++) {
        const float *a = A + (size_t)i * n;
        float32x4_t s[8];
        for (int u = 0; u < 8; u++) s[u] = vdupq_n_f32(0.f);
        int j = 0;
        for (; j + 32 <= n; j += 32)
#pragma unroll
            for (int u = 0; u < 8; u++) s[u] = vfmaq_f32(s[u], vld1q_f32(a + j + 4 * u), vld1q_f32(x + j + 4 * u));
        float32x4_t t = vaddq_f32(vaddq_f32(vaddq_f32(s[0], s[1]), vaddq_f32(s[2], s[3])),
                                  vaddq_f32(vaddq_f32(s[4], s[5]), vaddq_f32(s[6], s[7])));
        float acc = vaddvq_f32(t);
        for (; j < n; j++) acc += a[j] * x[j];
        y[i] = acc;
    }
}

// One tile of W columns of row i, accumulated in registers across all nonzeros of the row.
#define SPMM_TILE(W)                                                                              \
    static inline __attribute__((always_inline)) void tile##W(const Csr *A, const float *B,       \
                                                              float *out, int k, int j, int i) {  \
        float32x4_t acc[W / 4];                                                                   \
        _Pragma("unroll") for (int u = 0; u < W / 4; u++) acc[u] = vdupq_n_f32(0.f);              \
        for (int64_t p = A->row_ptr[i]; p < A->row_ptr[i + 1]; p++) {                             \
            const float *b = B + (size_t)A->col[p] * k + j;                                       \
            float v = A->val[p];                                                                  \
            _Pragma("unroll") for (int u = 0; u < W / 4; u++)                                     \
                acc[u] = vfmaq_n_f32(acc[u], vld1q_f32(b + 4 * u), v);                            \
        }                                                                                         \
        _Pragma("unroll") for (int u = 0; u < W / 4; u++) vst1q_f32(out + j + 4 * u, acc[u]);     \
    }
SPMM_TILE(4)
SPMM_TILE(8)
SPMM_TILE(16)
SPMM_TILE(32)
SPMM_TILE(64)

#define SPMM_ROWS(W)                                                                          \
    static void rows##W(const Csr *A, const float *B, float *C, int k, int r0, int r1) {      \
        for (int i = r0; i < r1; i++) {                                                       \
            float *out = C + (size_t)i * k;                                                   \
            int j = 0;                                                                        \
            for (; j + W <= k; j += W) tile##W(A, B, out, k, j, i);                           \
            /* leftover columns: widest tile that still fits */                               \
            if (W > 32 && j + 32 <= k) { tile32(A, B, out, k, j, i); j += 32; }               \
            if (W > 16 && j + 16 <= k) { tile16(A, B, out, k, j, i); j += 16; }               \
            if (W > 8 && j + 8 <= k) { tile8(A, B, out, k, j, i); j += 8; }                   \
            if (W > 4 && j + 4 <= k) { tile4(A, B, out, k, j, i); j += 4; }                   \
            for (; j < k; j++) {                                                              \
                float s = 0.f;                                                                \
                for (int64_t p = A->row_ptr[i]; p < A->row_ptr[i + 1]; p++)                   \
                    s += A->val[p] * B[(size_t)A->col[p] * k + j];                            \
                out[j] = s;                                                                   \
            }                                                                                 \
        }                                                                                     \
    }
SPMM_ROWS(4)
SPMM_ROWS(8)
SPMM_ROWS(16)
SPMM_ROWS(32)
SPMM_ROWS(64)

void spmm_rows_simd(const Csr *A, const float *B, float *C, int k, int tile, int r0, int r1) {
    switch (tile) {
        case 4: rows4(A, B, C, k, r0, r1); break;
        case 8: rows8(A, B, C, k, r0, r1); break;
        case 16: rows16(A, B, C, k, r0, r1); break;
        case 64: rows64(A, B, C, k, r0, r1); break;
        default: rows32(A, B, C, k, r0, r1); break;
    }
}

void spmv_rows_neon_gather(const Csr *A, const float *x, float *y, int r0, int r1) {
    for (int i = r0; i < r1; i++) {
        int64_t p = A->row_ptr[i], end = A->row_ptr[i + 1];
        float32x4_t acc = vdupq_n_f32(0.f);
        for (; p + 4 <= end; p += 4) {  // NEON has no gather: four separate lane loads
            float32x4_t xv = vdupq_n_f32(0.f);
            xv = vld1q_lane_f32(x + A->col[p], xv, 0);
            xv = vld1q_lane_f32(x + A->col[p + 1], xv, 1);
            xv = vld1q_lane_f32(x + A->col[p + 2], xv, 2);
            xv = vld1q_lane_f32(x + A->col[p + 3], xv, 3);
            acc = vfmaq_f32(acc, vld1q_f32(A->val + p), xv);
        }
        float s = vaddvq_f32(acc);
        for (; p < end; p++) s += A->val[p] * x[A->col[p]];
        y[i] = s;
    }
}

// unblocked i-k-j with a vectorized inner loop: SIMD without tiling
void gemm_ikj_simd(int n, int k, const float *A, const float *B, float *C, int r0, int r1) {
    for (int i = r0; i < r1; i++) {
        float *c = C + (size_t)i * k;
        memset(c, 0, (size_t)k * sizeof(float));
        for (int q = 0; q < n; q++) {
            float a = A[(size_t)i * n + q];
            const float *b = B + (size_t)q * k;
            int j = 0;
            for (; j + 16 <= k; j += 16)
#pragma unroll
                for (int u = 0; u < 4; u++) vst1q_f32(c + j + 4 * u, vfmaq_n_f32(vld1q_f32(c + j + 4 * u), vld1q_f32(b + j + 4 * u), a));
            for (; j < k; j++) c[j] += a * b[j];
        }
    }
}
