// Thread pool, matrix generators, dense-to-CSR conversion and the multiply drivers.
#pragma once
#include "common.h"
#include "kernels.h"

// ---- pool: persistent workers; the caller is worker 0 --------------------------------------
typedef void (*TaskFn)(void *ctx, int task, int worker);
typedef struct { double instructions, cycles, super_cycles, cpu_ns; } PoolCounts;

void pool_start(int threads);
void pool_stop(void);
int pool_threads(void);
// Run tasks 0..ntasks-1. dynamic = 0: worker w runs the tasks with task % threads == w.
// dynamic = 1: workers take the next task from a shared counter.
void pool_run(TaskFn fn, void *ctx, int ntasks, int dynamic);
void pool_counts_reset(void);
PoolCounts pool_counts(void);

// ---- matrices -----------------------------------------------------------------------------
// structure: "uniform", "banded", "block", "skewed"
Csr csr_generate(int m, int n, double density, const char *structure, uint64_t seed);
void csr_free(Csr *A);
int csr_valid(const Csr *A);
void csr_to_dense(const Csr *A, float *D);
float *dense_random(int rows, int cols, uint64_t seed);
Csr csr_from_dense(const float *D, int m, int n, int parallel);

// ---- drivers ------------------------------------------------------------------------------
typedef enum { SCHED_ROWS, SCHED_NNZ, SCHED_DYNAMIC } Sched;
// block > 0 forces the number of rows per task under either schedule (static: round-robin).
typedef struct { int simd, kc, mc; Sched sched; int block; } DenseOpts;
void dense_multiply(const float *A, const float *B, float *C, int m, int n, int k, DenseOpts o);

typedef enum { SP_SIMD, SP_SCALAR, SP_GATHER, SP_COLMAJOR } SparseImpl;
typedef struct { SparseImpl impl; int tile; Sched sched; } SparseOpts;
void sparse_multiply(const Csr *A, const float *B, float *C, int k, SparseOpts o);
