#include "runtime.h"
#include <math.h>
#include <stdatomic.h>

// ============================ thread pool ===================================================
static struct {
    int threads, ntasks, dynamic, running, stop;
    unsigned generation;
    TaskFn fn;
    void *ctx;
    atomic_int next;
    pthread_t th[64];
    pthread_mutex_t lock;
    pthread_cond_t start, done;
    PoolCounts counts;
} P = { .threads = 1, .lock = PTHREAD_MUTEX_INITIALIZER, .start = PTHREAD_COND_INITIALIZER, .done = PTHREAD_COND_INITIALIZER };

static void run_tasks(int w) {
    Counts a = read_counts();
    if (P.dynamic) {
        int t;
        while ((t = atomic_fetch_add(&P.next, 1)) < P.ntasks) P.fn(P.ctx, t, w);
    } else {
        for (int t = w; t < P.ntasks; t += P.threads) P.fn(P.ctx, t, w);
    }
    Counts b = read_counts();
    mach_timebase_info_data_t tb;
    mach_timebase_info(&tb);
    pthread_mutex_lock(&P.lock);
    for (int l = 0; l < 2; l++) {
        double cyc = (double)(b.level[l].cycles - a.level[l].cycles);
        P.counts.instructions += (double)(b.level[l].instructions - a.level[l].instructions);
        P.counts.cycles += cyc;
        if (l == 0) P.counts.super_cycles += cyc;
        P.counts.cpu_ns += (double)(b.level[l].user_mach - a.level[l].user_mach + b.level[l].system_mach - a.level[l].system_mach)
                           * tb.numer / tb.denom;
    }
    pthread_mutex_unlock(&P.lock);
}

static void *worker(void *arg) {
    int w = (int)(intptr_t)arg;
    unsigned seen = 0;
    qos_interactive();
    pthread_mutex_lock(&P.lock);
    for (;;) {
        while (P.generation == seen && !P.stop) pthread_cond_wait(&P.start, &P.lock);
        if (P.stop) break;
        seen = P.generation;
        pthread_mutex_unlock(&P.lock);
        run_tasks(w);
        pthread_mutex_lock(&P.lock);
        if (--P.running == 0) pthread_cond_signal(&P.done);
    }
    pthread_mutex_unlock(&P.lock);
    return NULL;
}

void pool_start(int threads) {
    P.threads = threads < 1 ? 1 : (threads > 64 ? 64 : threads);
    P.stop = 0;
    P.generation = 0;
    for (int w = 1; w < P.threads; w++)
        if (pthread_create(&P.th[w], NULL, worker, (void *)(intptr_t)w) != 0) { fprintf(stderr, "pthread_create failed\n"); exit(2); }
}

void pool_stop(void) {
    pthread_mutex_lock(&P.lock);
    P.stop = 1;
    pthread_cond_broadcast(&P.start);
    pthread_mutex_unlock(&P.lock);
    for (int w = 1; w < P.threads; w++) pthread_join(P.th[w], NULL);
    P.threads = 1;
}

int pool_threads(void) { return P.threads; }

void pool_run(TaskFn fn, void *ctx, int ntasks, int dynamic) {
    pthread_mutex_lock(&P.lock);
    P.fn = fn; P.ctx = ctx; P.ntasks = ntasks; P.dynamic = dynamic;
    atomic_store(&P.next, 0);
    P.running = P.threads - 1;
    P.generation++;
    if (P.threads > 1) pthread_cond_broadcast(&P.start);
    pthread_mutex_unlock(&P.lock);
    run_tasks(0);
    pthread_mutex_lock(&P.lock);
    while (P.running > 0) pthread_cond_wait(&P.done, &P.lock);
    pthread_mutex_unlock(&P.lock);
}

void pool_counts_reset(void) { memset(&P.counts, 0, sizeof P.counts); }
PoolCounts pool_counts(void) { return P.counts; }

// ============================ matrices ======================================================
static int cmp_i32(const void *a, const void *b) {
    int32_t x = *(const int32_t *)a, y = *(const int32_t *)b;
    return (x > y) - (x < y);
}

// `count` distinct columns in [lo, hi), ascending. mark[] must be all zero and is restored.
static void pick_columns(Rng *r, int lo, int hi, int count, int32_t *out, uint8_t *mark) {
    int range = hi - lo;
    if (count * 3 >= range) {  // dense row: selection sampling, already ordered
        int need = count, w = 0;
        for (int j = 0; j < range && need; j++)
            if (rng_below(r, (uint64_t)(range - j)) < (uint64_t)need) { out[w++] = lo + j; need--; }
        return;
    }
    for (int w = 0; w < count;) {
        int c = (int)rng_below(r, (uint64_t)range);
        if (!mark[c]) { mark[c] = 1; out[w++] = lo + c; }
    }
    qsort(out, (size_t)count, sizeof(int32_t), cmp_i32);
    for (int w = 0; w < count; w++) mark[out[w] - lo] = 0;
}

Csr csr_generate(int m, int n, double density, const char *structure, uint64_t seed) {
    Csr A = { .m = m, .n = n };
    Rng r = { seed };
    int64_t target = llround(density * m * n);
    int *len = calloc((size_t)m, sizeof(int));
    if (!strcmp(structure, "skewed")) {
        // Row lengths fall off as a power law and the long rows sit together at the top.
        double sum = 0;
        for (int i = 0; i < m; i++) sum += pow(i + 1.0, -0.8);
        for (int i = 0; i < m; i++) len[i] = (int)llround(target * pow(i + 1.0, -0.8) / sum);
    } else {
        for (int i = 0; i < m; i++) len[i] = (int)((target * (i + 1)) / m - (target * i) / m);
    }
    for (int i = 0; i < m; i++) if (len[i] > n) len[i] = n;
    A.row_ptr = xalloc((size_t)(m + 1) * sizeof(int64_t));
    A.row_ptr[0] = 0;
    int is_block = !strcmp(structure, "block");
    if (is_block) for (int i = 0; i < m; i++) len[i] = len[i - i % 8] / 8 * 8;  // 8 rows share 8-wide blocks
    for (int i = 0; i < m; i++) A.row_ptr[i + 1] = A.row_ptr[i] + len[i];
    A.nnz = A.row_ptr[m];
    A.col = xalloc((size_t)A.nnz * sizeof(int32_t));
    A.val = xalloc((size_t)A.nnz * sizeof(float));
    uint8_t *mark = calloc((size_t)n, 1);
    int32_t *blocks = malloc((size_t)(n / 8 + 1) * sizeof(int32_t));
    for (int i = 0; i < m; i++) {
        int32_t *out = A.col + A.row_ptr[i];
        if (!strcmp(structure, "banded")) {
            // columns drawn from a window around the diagonal, twice as wide as the row
            int width = len[i] * 2 > 8 ? len[i] * 2 : 8;
            if (width > n) width = n;
            int64_t centre = (int64_t)i * n / m;
            int lo = (int)(centre - width / 2);
            if (lo < 0) lo = 0;
            if (lo + width > n) lo = n - width;
            pick_columns(&r, lo, lo + width, len[i], out, mark);
        } else if (is_block) {
            int nb = len[i] / 8;
            if (i % 8 == 0) pick_columns(&r, 0, n / 8, nb, blocks, mark);
            for (int b = 0; b < nb; b++)
                for (int u = 0; u < 8; u++) out[b * 8 + u] = blocks[b] * 8 + u;
        } else {
            pick_columns(&r, 0, n, len[i], out, mark);
        }
        for (int64_t p = A.row_ptr[i]; p < A.row_ptr[i + 1]; p++) A.val[p] = rng_value(&r);
    }
    free(blocks); free(mark); free(len);
    return A;
}

void csr_free(Csr *A) { free(A->row_ptr); free(A->col); free(A->val); memset(A, 0, sizeof *A); }

int csr_valid(const Csr *A) {
    if (A->row_ptr[0] != 0 || A->row_ptr[A->m] != A->nnz) return 0;
    for (int i = 0; i < A->m; i++) {
        if (A->row_ptr[i + 1] < A->row_ptr[i]) return 0;
        for (int64_t p = A->row_ptr[i]; p < A->row_ptr[i + 1]; p++) {
            if (A->col[p] < 0 || A->col[p] >= A->n) return 0;
            if (p > A->row_ptr[i] && A->col[p] <= A->col[p - 1]) return 0;
        }
    }
    return 1;
}

void csr_to_dense(const Csr *A, float *D) {
    memset(D, 0, (size_t)A->m * A->n * sizeof(float));
    for (int i = 0; i < A->m; i++)
        for (int64_t p = A->row_ptr[i]; p < A->row_ptr[i + 1]; p++) D[(size_t)i * A->n + A->col[p]] = A->val[p];
}

float *dense_random(int rows, int cols, uint64_t seed) {
    float *d = xalloc((size_t)rows * cols * sizeof(float));
    Rng r = { seed };
    for (size_t i = 0; i < (size_t)rows * cols; i++) d[i] = rng_value(&r);
    return d;
}

// Two passes over the dense matrix: count per row, prefix sum, then fill.
typedef struct { const float *D; Csr *A; int chunk; } ConvCtx;
static void conv_count(void *c, int t, int w) {
    (void)w;
    ConvCtx *x = c;
    int r0 = t * x->chunk, r1 = r0 + x->chunk < x->A->m ? r0 + x->chunk : x->A->m, n = x->A->n;
    for (int i = r0; i < r1; i++) {
        const float *row = x->D + (size_t)i * n;
        int64_t count = 0;
        for (int j = 0; j < n; j++) count += row[j] != 0.f;
        x->A->row_ptr[i + 1] = count;
    }
}
static void conv_fill(void *c, int t, int w) {
    (void)w;
    ConvCtx *x = c;
    int r0 = t * x->chunk, r1 = r0 + x->chunk < x->A->m ? r0 + x->chunk : x->A->m, n = x->A->n;
    for (int i = r0; i < r1; i++) {
        const float *row = x->D + (size_t)i * n;
        int64_t p = x->A->row_ptr[i];
        for (int j = 0; j < n; j++)
            if (row[j] != 0.f) { x->A->col[p] = j; x->A->val[p] = row[j]; p++; }
    }
}

Csr csr_from_dense(const float *D, int m, int n, int parallel) {
    Csr A = { .m = m, .n = n };
    A.row_ptr = xalloc((size_t)(m + 1) * sizeof(int64_t));
    int tasks = parallel ? pool_threads() * 4 : 1;
    ConvCtx x = { D, &A, (m + tasks - 1) / tasks };
    tasks = (m + x.chunk - 1) / x.chunk;
    if (parallel) pool_run(conv_count, &x, tasks, 1); else conv_count(&x, 0, 0);
    A.row_ptr[0] = 0;
    for (int i = 0; i < m; i++) A.row_ptr[i + 1] += A.row_ptr[i];
    A.nnz = A.row_ptr[m];
    A.col = xalloc((size_t)A.nnz * sizeof(int32_t));
    A.val = xalloc((size_t)A.nnz * sizeof(float));
    if (parallel) pool_run(conv_fill, &x, tasks, 1); else conv_fill(&x, 0, 0);
    return A;
}

// ============================ drivers =======================================================
static float *g_bpack, *g_apack[64];
static size_t g_bpack_cap, g_apack_cap[64];

static float *grow(float **buf, size_t *cap, size_t floats) {
    if (floats > *cap) {
        free(*buf);
        *buf = xalloc(floats * sizeof(float));
        *cap = floats;
    }
    return *buf;
}

typedef struct {
    GemmPlan plan;
    const float *A, *B;
    float *C;
    int mc, npanels, panels_per_task;
} DenseCtx;

static void dense_pack_task(void *c, int t, int w) {
    (void)w;
    DenseCtx *x = c;
    int a = t * x->panels_per_task, b = a + x->panels_per_task < x->npanels ? a + x->panels_per_task : x->npanels;
    gemm_pack_b(&x->plan, x->B, a, b);
}

static void dense_rows_task(void *c, int t, int w) {
    DenseCtx *x = c;
    int r0 = t * x->mc, r1 = r0 + x->mc < x->plan.m ? r0 + x->mc : x->plan.m;
    if (x->plan.k == 1) {
        if (x->plan.simd) gemv_rows_simd(x->plan.n, x->A, x->B, x->C, r0, r1);
        else gemv_rows_scalar(x->plan.n, x->A, x->B, x->C, r0, r1);
        return;
    }
    size_t need = (size_t)(x->mc + 8) * (size_t)x->plan.kc;
    float *ap = grow(&g_apack[w], &g_apack_cap[w], need);
    if (x->plan.simd) gemm_rows_simd(&x->plan, x->A, x->C, r0, r1, ap);
    else gemm_rows_scalar(&x->plan, x->A, x->C, r0, r1, ap);
}

void dense_multiply(const float *A, const float *B, float *C, int m, int n, int k, DenseOpts o) {
    int mr = o.simd ? SIMD_MR : SCALAR_MR, nr = o.simd ? SIMD_NR : SCALAR_NR, T = pool_threads();
    DenseCtx x = { .plan = { .m = m, .n = n, .k = k, .kc = o.kc, .mr = mr, .nr = nr, .simd = o.simd }, .A = A, .B = B, .C = C };
    // Row block handed to a worker. With dynamic scheduling use several blocks per thread.
    int mc = o.mc;
    if (o.sched == SCHED_DYNAMIC && T > 1 && m / (T * 6) < mc) mc = m / (T * 6);
    if (o.sched != SCHED_DYNAMIC && T > 1) mc = (m + T - 1) / T;  // one equal block per thread
    if (o.block > 0) mc = o.block;  // matched-block comparison of the two schedules
    mc = mc < mr ? mr : (mc + mr - 1) / mr * mr;
    x.mc = mc;
    if (k > 1) {
        x.plan.bpack = grow(&g_bpack, &g_bpack_cap, gemm_bpack_floats(n, k, nr));
        x.npanels = (k + nr - 1) / nr;
        x.panels_per_task = x.npanels / (T * 2) > 0 ? x.npanels / (T * 2) : 1;
        pool_run(dense_pack_task, &x, (x.npanels + x.panels_per_task - 1) / x.panels_per_task, 1);
    }
    // Default static schedule: one task per thread covering its whole share of rows (o.mc is ignored).
    pool_run(dense_rows_task, &x, (m + mc - 1) / mc, o.sched == SCHED_DYNAMIC);
}

typedef struct {
    const Csr *A;
    const float *B;
    float *C;
    int k;
    SparseOpts o;
    int *bounds;  // task t handles rows bounds[t] .. bounds[t+1]
} SparseCtx;

static void sparse_task(void *c, int t, int w) {
    (void)w;
    SparseCtx *x = c;
    int r0 = x->bounds[t], r1 = x->bounds[t + 1];
    switch (x->o.impl) {
        case SP_SIMD:
            if (x->k == 1) spmv_rows_scalar(x->A, x->B, x->C, r0, r1);  // no SIMD path for one column
            else spmm_rows_simd(x->A, x->B, x->C, x->k, x->o.tile, r0, r1);
            break;
        case SP_SCALAR:
            if (x->k == 1) spmv_rows_scalar(x->A, x->B, x->C, r0, r1);
            else spmm_rows_scalar(x->A, x->B, x->C, x->k, r0, r1);
            break;
        case SP_GATHER: spmv_rows_neon_gather(x->A, x->B, x->C, r0, r1); break;
        case SP_COLMAJOR: spmm_rows_colmajor(x->A, x->B, x->C, x->k, r0, r1); break;
    }
}

void sparse_multiply(const Csr *A, const float *B, float *C, int k, SparseOpts o) {
    int T = pool_threads();
    int tasks = T == 1 ? 1 : (o.sched == SCHED_DYNAMIC ? T * 16 : T);
    if (tasks > A->m) tasks = A->m;
    static int bounds[64 * 16 + 1];
    bounds[0] = 0;
    for (int t = 1; t < tasks; t++) {
        if (o.sched == SCHED_ROWS) {
            bounds[t] = (int)((int64_t)A->m * t / tasks);
        } else {  // first row whose prefix reaches t/tasks of the nonzeros
            int64_t want = A->nnz * t / tasks;
            int lo = bounds[t - 1], hi = A->m;
            while (lo < hi) {
                int mid = (lo + hi) / 2;
                if (A->row_ptr[mid] < want) lo = mid + 1; else hi = mid;
            }
            bounds[t] = lo;
        }
    }
    bounds[tasks] = A->m;
    SparseCtx x = { A, B, C, k, o, bounds };
    pool_run(sparse_task, &x, tasks, o.sched == SCHED_DYNAMIC);
}
