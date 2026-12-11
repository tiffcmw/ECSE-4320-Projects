// Dense GEMM and CSR SpMM kernels (single precision), written for this project.
// C = A * B, with A m x n (dense row-major or CSR), B n x k, C m x k.
#pragma once
#include <stddef.h>
#include <stdint.h>

typedef struct {
    int m, n;
    int64_t nnz;
    int64_t *row_ptr;  // m + 1 entries
    int32_t *col;      // nnz entries, ascending within a row
    float *val;        // nnz entries
} Csr;

// ---- dense -------------------------------------------------------------------------------
// Packed, blocked GEMM. B is packed once into column panels; each row block of A is packed
// and multiplied by a register micro-kernel. SIMD: 6 x 16 NEON. Scalar: 4 x 4.
#define SIMD_MR 6
#define SIMD_NR 16
#define SCALAR_MR 4
#define SCALAR_NR 4

typedef struct {
    int m, n, k, kc, mr, nr, simd;
    float *bpack;  // (n x ceil(k/nr)*nr) floats
} GemmPlan;

size_t gemm_bpack_floats(int n, int k, int nr);
// pack B panels [first, last) where a panel is nr columns
void gemm_pack_b(const GemmPlan *p, const float *B, int first_panel, int last_panel);
// C rows [r0, r1) = A rows * B; apack must hold at least (r1-r0 rounded up to mr) * kc floats
void gemm_rows_simd(const GemmPlan *p, const float *A, float *C, int r0, int r1, float *apack);
void gemm_rows_scalar(const GemmPlan *p, const float *A, float *C, int r0, int r1, float *apack);

// unblocked references for the tiling study
void gemm_naive_ijk(int m, int n, int k, const float *A, const float *B, float *C, int r0, int r1);
void gemm_ikj(int m, int n, int k, const float *A, const float *B, float *C, int r0, int r1);
void gemm_ikj_simd(int n, int k, const float *A, const float *B, float *C, int r0, int r1);

// dense matrix-vector product (k = 1)
void gemv_rows_simd(int n, const float *A, const float *x, float *y, int r0, int r1);
void gemv_rows_scalar(int n, const float *A, const float *x, float *y, int r0, int r1);

// ---- sparse ------------------------------------------------------------------------------
// Row-major B and C. tile = number of columns of C held in registers: 4, 8, 16, 32 or 64.
void spmm_rows_simd(const Csr *A, const float *B, float *C, int k, int tile, int r0, int r1);
// same loop structure compiled without vectorization, tile of 8 scalar accumulators
void spmm_rows_scalar(const Csr *A, const float *B, float *C, int k, int r0, int r1);
// k = 1
void spmv_rows_scalar(const Csr *A, const float *x, float *y, int r0, int r1);
// "optimized" NEON that vectorizes across nonzeros and has to load x one lane at a time
void spmv_rows_neon_gather(const Csr *A, const float *x, float *y, int r0, int r1);
// column-major B (n x k) and C (m x k): one sparse matrix-vector product per column
void spmm_rows_colmajor(const Csr *A, const float *B, float *C, int k, int r0, int r1);
