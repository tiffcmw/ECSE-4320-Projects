// Correctness tests. Every kernel is compared with a double-precision triple loop, element by
// element, against the rounding bound |error| <= (n + 8) * eps * (|A| |B|).
#include "runtime.h"
#include <Accelerate/Accelerate.h>
#include <float.h>
#include <math.h>

static int checks, failures;
#define CHECK(cond, ...)                                          \
    do {                                                          \
        checks++;                                                 \
        if (!(cond)) {                                            \
            failures++;                                           \
            printf("FAIL: "); printf(__VA_ARGS__); printf("\n");  \
        }                                                         \
    } while (0)

static void reference(const float *A, const float *B, int m, int n, int k, double *ref, double *mag) {
    for (int i = 0; i < m; i++)
        for (int j = 0; j < k; j++) {
            double s = 0, a = 0;
            for (int q = 0; q < n; q++) {
                double p = (double)A[(size_t)i * n + q] * B[(size_t)q * k + j];
                s += p; a += fabs(p);
            }
            ref[(size_t)i * k + j] = s;
            mag[(size_t)i * k + j] = a;
        }
}

// number of elements of a row-major C outside the bound
static int mismatches(const float *C, const double *ref, const double *mag, int m, int n, int k) {
    int bad = 0;
    for (size_t i = 0; i < (size_t)m * k; i++)
        if (!(fabs(C[i] - ref[i]) <= (n + 8) * (double)FLT_EPSILON * mag[i] + 1e-30)) bad++;
    return bad;
}

static void poison(float *C, size_t count) {
    for (size_t i = 0; i < count; i++) C[i] = NAN;  // stale or unwritten elements must show
}

static void test_shape(int m, int n, int k, double density, const char *structure, int threads, uint64_t seed) {
    Csr A = csr_generate(m, n, density, structure, seed);
    CHECK(csr_valid(&A), "csr invariants %dx%d d=%g %s", m, n, density, structure);
    float *D = xalloc((size_t)m * n * 4);
    csr_to_dense(&A, D);
    float *B = dense_random(n, k, seed + 1), *C = xalloc((size_t)m * k * 4);
    for (size_t i = 0; i < (size_t)n * k; i += 3) B[i] = -B[i];  // mixed signs
    double *ref = malloc((size_t)m * k * 8), *mag = malloc((size_t)m * k * 8);
    reference(D, B, m, n, k, ref, mag);
    const char *where = "shape";
    (void)where;
#define VERIFY(name) CHECK(mismatches(C, ref, mag, m, n, k) == 0, "%s m=%d n=%d k=%d d=%g %s T=%d", name, m, n, k, density, structure, threads)

    // conversion: serial and parallel must reproduce the generator exactly
    for (int par = 0; par < 2; par++) {
        Csr c = csr_from_dense(D, m, n, par);
        int same = c.nnz == A.nnz && !memcmp(c.row_ptr, A.row_ptr, (size_t)(m + 1) * 8)
                   && !memcmp(c.col, A.col, (size_t)A.nnz * 4) && !memcmp(c.val, A.val, (size_t)A.nnz * 4);
        CHECK(same, "dense->csr roundtrip parallel=%d m=%d n=%d d=%g %s", par, m, n, density, structure);
        csr_free(&c);
    }
    for (int simd = 0; simd < 2; simd++)
        for (int sched = 0; sched < 2; sched++) {
            DenseOpts o = { .simd = simd, .kc = sched ? 256 : 16, .mc = sched ? 192 : 12, .sched = sched ? SCHED_DYNAMIC : SCHED_ROWS };
            poison(C, (size_t)m * k);
            dense_multiply(D, B, C, m, n, k, o);
            VERIFY(simd ? "dense simd" : "dense scalar");
        }
    // forced block size under both schedules, including blocks smaller than the micro-kernel
    int blocks[] = { 1, 7, 18, 108 };
    for (int b = 0; b < 4; b++)
        for (int sched = 0; sched < 2; sched++) {
            DenseOpts o = { .simd = 1, .kc = 256, .mc = 192, .sched = sched ? SCHED_DYNAMIC : SCHED_ROWS, .block = blocks[b] };
            poison(C, (size_t)m * k);
            dense_multiply(D, B, C, m, n, k, o);
            VERIFY("dense forced block");
        }
    int tiles[] = { 4, 8, 16, 32, 64 };
    Sched scheds[] = { SCHED_ROWS, SCHED_NNZ, SCHED_DYNAMIC };
    for (int s = 0; s < 3; s++) {
        for (int t = 0; t < 5; t++) {
            poison(C, (size_t)m * k);
            sparse_multiply(&A, B, C, k, (SparseOpts){ SP_SIMD, tiles[t], scheds[s] });
            VERIFY("spmm simd");
        }
        poison(C, (size_t)m * k);
        sparse_multiply(&A, B, C, k, (SparseOpts){ SP_SCALAR, 8, scheds[s] });
        VERIFY("spmm scalar");
    }
    if (k == 1) {
        poison(C, (size_t)m);
        sparse_multiply(&A, B, C, 1, (SparseOpts){ SP_GATHER, 0, SCHED_DYNAMIC });
        VERIFY("spmv gather");
    }
    // column-major B and C: transpose B in, transpose C out
    float *Bc = xalloc((size_t)n * k * 4), *Cc = xalloc((size_t)m * k * 4);
    for (int i = 0; i < n; i++)
        for (int j = 0; j < k; j++) Bc[(size_t)j * n + i] = B[(size_t)i * k + j];
    poison(Cc, (size_t)m * k);
    sparse_multiply(&A, Bc, Cc, k, (SparseOpts){ SP_COLMAJOR, 0, SCHED_DYNAMIC });
    for (int i = 0; i < m; i++)
        for (int j = 0; j < k; j++) C[(size_t)i * k + j] = Cc[(size_t)j * m + i];
    VERIFY("spmm colmajor");

    poison(C, (size_t)m * k);
    gemm_naive_ijk(m, n, k, D, B, C, 0, m);
    VERIFY("naive ijk");
    poison(C, (size_t)m * k);
    gemm_ikj(m, n, k, D, B, C, 0, m);
    VERIFY("ikj scalar");
    poison(C, (size_t)m * k);
    gemm_ikj_simd(n, k, D, B, C, 0, m);
    VERIFY("ikj simd");
    // third party reference: Accelerate must agree with the double-precision loop too
    poison(C, (size_t)m * k);
    cblas_sgemm(CblasRowMajor, CblasNoTrans, CblasNoTrans, m, k, n, 1.f, D, n, B, k, 0.f, C, k);
    VERIFY("accelerate sgemm");

    free(Bc); free(Cc); free(ref); free(mag); free(C); free(B); free(D);
    csr_free(&A);
}

int main(void) {
    int shapes[][3] = { {1, 1, 1}, {5, 7, 3}, {6, 16, 16}, {7, 17, 17}, {13, 13, 1}, {64, 64, 64}, {97, 211, 35},
                        {200, 90, 100}, {33, 300, 5}, {301, 299, 131}, {512, 512, 1}, {1000, 40, 17} };
    double densities[] = { 0.0, 0.001, 0.05, 0.5, 1.0 };
    const char *structures[] = { "uniform", "banded", "block", "skewed" };
    int thread_counts[] = { 1, 3, 18 };
    for (int t = 0; t < 3; t++) {
        pool_start(thread_counts[t]);
        for (size_t s = 0; s < sizeof shapes / sizeof shapes[0]; s++) {
            int m = shapes[s][0], n = shapes[s][1], k = shapes[s][2];
            test_shape(m, n, k, densities[s % 5], "uniform", thread_counts[t], 100 + s);
            test_shape(m, n, k, 0.05, structures[s % 4], thread_counts[t], 200 + s);
        }
        for (int d = 0; d < 5; d++)
            for (int st = 0; st < 4; st++)
                if (st != 2 || d > 1) test_shape(160, 176, 70, densities[d], structures[st], thread_counts[t], 300 + d);
        // randomized shapes
        Rng r = { 7 + (uint64_t)t };
        for (int trial = 0; trial < 40; trial++) {
            int m = 1 + (int)rng_below(&r, 220), n = 1 + (int)rng_below(&r, 220), k = trial % 5 == 0 ? 1 : 1 + (int)rng_below(&r, 140);
            test_shape(m, n, k, rng_unit(&r) * 0.6, structures[trial % 2], thread_counts[t], 1000 + trial);
        }
        pool_stop();
    }
    // the checker itself must notice a single wrong element
    float C[4] = { 1, 2, 3, 4 };
    double ref[4] = { 1, 2, 3, 4 }, mag[4] = { 1, 2, 3, 4 };
    CHECK(mismatches(C, ref, mag, 2, 2, 2) == 0, "checker accepts exact result");
    C[2] += 0.01f;
    CHECK(mismatches(C, ref, mag, 2, 2, 2) == 1, "checker rejects a perturbed element");

    printf("%d checks, %d failures\n", checks, failures);
    puts(failures ? "TESTS FAILED" : "all tests passed");
    return failures != 0;
}
