// Scalar kernels. Built with -O3 -mcpu=native -fno-vectorize -fno-slp-vectorize, so that
// "SIMD against scalar" changes the vector width and nothing else in the loop structure.
#include "kernels.h"
#include <string.h>

static inline void micro_4x4(int kc, const float *a, const float *b, float *C, size_t ldc) {
    float c00 = C[0], c01 = C[1], c02 = C[2], c03 = C[3];
    float c10 = C[ldc], c11 = C[ldc + 1], c12 = C[ldc + 2], c13 = C[ldc + 3];
    float c20 = C[2 * ldc], c21 = C[2 * ldc + 1], c22 = C[2 * ldc + 2], c23 = C[2 * ldc + 3];
    float c30 = C[3 * ldc], c31 = C[3 * ldc + 1], c32 = C[3 * ldc + 2], c33 = C[3 * ldc + 3];
    for (int p = 0; p < kc; p++, a += 4, b += 4) {
        float a0 = a[0], a1 = a[1], a2 = a[2], a3 = a[3], b0 = b[0], b1 = b[1], b2 = b[2], b3 = b[3];
        c00 += a0 * b0; c01 += a0 * b1; c02 += a0 * b2; c03 += a0 * b3;
        c10 += a1 * b0; c11 += a1 * b1; c12 += a1 * b2; c13 += a1 * b3;
        c20 += a2 * b0; c21 += a2 * b1; c22 += a2 * b2; c23 += a2 * b3;
        c30 += a3 * b0; c31 += a3 * b1; c32 += a3 * b2; c33 += a3 * b3;
    }
    C[0] = c00; C[1] = c01; C[2] = c02; C[3] = c03;
    C[ldc] = c10; C[ldc + 1] = c11; C[ldc + 2] = c12; C[ldc + 3] = c13;
    C[2 * ldc] = c20; C[2 * ldc + 1] = c21; C[2 * ldc + 2] = c22; C[2 * ldc + 3] = c23;
    C[3 * ldc] = c30; C[3 * ldc + 1] = c31; C[3 * ldc + 2] = c32; C[3 * ldc + 3] = c33;
}

void gemm_rows_scalar(const GemmPlan *p, const float *A, float *C, int r0, int r1, float *apack) {
    const int mr = SCALAR_MR, nr = SCALAR_NR, n = p->n, k = p->k, rows = r1 - r0;
    memset(C + (size_t)r0 * k, 0, (size_t)rows * k * sizeof(float));
    for (int pc = 0; pc < n; pc += p->kc) {
        int kc = (n - pc < p->kc) ? n - pc : p->kc;
        float *ap = apack;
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
                    micro_4x4(kc, a, bp, c, (size_t)k);
                } else {
                    float tmp[SCALAR_MR * SCALAR_NR] = {0};
                    micro_4x4(kc, a, bp, tmp, SCALAR_NR);
                    for (int i = 0; i < h; i++)
                        for (int x = 0; x < w; x++) c[(size_t)i * k + x] += tmp[i * SCALAR_NR + x];
                }
            }
        }
    }
}

void gemm_naive_ijk(int m, int n, int k, const float *A, const float *B, float *C, int r0, int r1) {
    (void)m;
    for (int i = r0; i < r1; i++)
        for (int j = 0; j < k; j++) {
            float s = 0.f;
            for (int q = 0; q < n; q++) s += A[(size_t)i * n + q] * B[(size_t)q * k + j];
            C[(size_t)i * k + j] = s;
        }
}

void gemm_ikj(int m, int n, int k, const float *A, const float *B, float *C, int r0, int r1) {
    (void)m;
    for (int i = r0; i < r1; i++) {
        float *c = C + (size_t)i * k;
        memset(c, 0, (size_t)k * sizeof(float));
        for (int q = 0; q < n; q++) {
            float a = A[(size_t)i * n + q];
            const float *b = B + (size_t)q * k;
            for (int j = 0; j < k; j++) c[j] += a * b[j];
        }
    }
}

void gemv_rows_scalar(int n, const float *A, const float *x, float *y, int r0, int r1) {
    for (int i = r0; i < r1; i++) {
        const float *a = A + (size_t)i * n;
        float s0 = 0, s1 = 0, s2 = 0, s3 = 0, s4 = 0, s5 = 0, s6 = 0, s7 = 0;
        int j = 0;
        for (; j + 8 <= n; j += 8) {
            s0 += a[j] * x[j]; s1 += a[j + 1] * x[j + 1]; s2 += a[j + 2] * x[j + 2]; s3 += a[j + 3] * x[j + 3];
            s4 += a[j + 4] * x[j + 4]; s5 += a[j + 5] * x[j + 5]; s6 += a[j + 6] * x[j + 6]; s7 += a[j + 7] * x[j + 7];
        }
        for (; j < n; j++) s0 += a[j] * x[j];
        y[i] = (s0 + s1) + (s2 + s3) + ((s4 + s5) + (s6 + s7));
    }
}

void spmm_rows_scalar(const Csr *A, const float *B, float *C, int k, int r0, int r1) {
    for (int i = r0; i < r1; i++) {
        float *out = C + (size_t)i * k;
        int64_t p0 = A->row_ptr[i], p1 = A->row_ptr[i + 1];
        int j = 0;
        for (; j + 8 <= k; j += 8) {
            float s0 = 0, s1 = 0, s2 = 0, s3 = 0, s4 = 0, s5 = 0, s6 = 0, s7 = 0;
            for (int64_t p = p0; p < p1; p++) {
                const float *b = B + (size_t)A->col[p] * k + j;
                float v = A->val[p];
                s0 += v * b[0]; s1 += v * b[1]; s2 += v * b[2]; s3 += v * b[3];
                s4 += v * b[4]; s5 += v * b[5]; s6 += v * b[6]; s7 += v * b[7];
            }
            out[j] = s0; out[j + 1] = s1; out[j + 2] = s2; out[j + 3] = s3;
            out[j + 4] = s4; out[j + 5] = s5; out[j + 6] = s6; out[j + 7] = s7;
        }
        for (; j < k; j++) {
            float s = 0.f;
            for (int64_t p = p0; p < p1; p++) s += A->val[p] * B[(size_t)A->col[p] * k + j];
            out[j] = s;
        }
    }
}

void spmv_rows_scalar(const Csr *A, const float *x, float *y, int r0, int r1) {
    for (int i = r0; i < r1; i++) {
        float s0 = 0, s1 = 0, s2 = 0, s3 = 0;  // four accumulators, so latency is not the limit
        int64_t p = A->row_ptr[i], end = A->row_ptr[i + 1];
        for (; p + 4 <= end; p += 4) {
            s0 += A->val[p] * x[A->col[p]];
            s1 += A->val[p + 1] * x[A->col[p + 1]];
            s2 += A->val[p + 2] * x[A->col[p + 2]];
            s3 += A->val[p + 3] * x[A->col[p + 3]];
        }
        for (; p < end; p++) s0 += A->val[p] * x[A->col[p]];
        y[i] = (s0 + s1) + (s2 + s3);
    }
}

void spmm_rows_colmajor(const Csr *A, const float *B, float *C, int k, int r0, int r1) {
    for (int j = 0; j < k; j++) spmv_rows_scalar(A, B + (size_t)j * A->n, C + (size_t)j * A->m, r0, r1);
}
