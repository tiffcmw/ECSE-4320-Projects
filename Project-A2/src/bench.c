// Benchmark runner. Usage: bench <jobs.txt> <out.csv> <round>
// Each line of the job file is one configuration given as key=value tokens. Setup (matrix
// generation, warm-up) is outside the timed region. A sample repeats the operation until at
// least MIN_SAMPLE_NS have passed and reports the time of one operation.
#include "runtime.h"
#include "fma_gen.h"
#include <Accelerate/Accelerate.h>
#include <arm_neon.h>
#include <notify.h>
#include <sys/stat.h>

#define MIN_SAMPLE_NS 3000000ULL

typedef struct {
    char exp[24], op[12], structure[10], impl[10], sched[10];
    int m, n, k, threads, tile, kc, mc, reps, block;
    double density;
    size_t size;
} Job;

static Job parse(char *line) {
    Job j = { .m = 0, .n = 0, .k = 0, .threads = 1, .tile = 32, .kc = 256, .mc = 192, .reps = 3, .density = 1.0 };
    strcpy(j.structure, "uniform"); strcpy(j.impl, "simd"); strcpy(j.sched, "dynamic");
    for (char *t = strtok(line, " \n"); t; t = strtok(NULL, " \n")) {
        char *v = strchr(t, '=');
        if (!v) continue;
        *v++ = 0;
        if (!strcmp(t, "exp")) snprintf(j.exp, sizeof j.exp, "%s", v);
        else if (!strcmp(t, "op")) snprintf(j.op, sizeof j.op, "%s", v);
        else if (!strcmp(t, "struct")) snprintf(j.structure, sizeof j.structure, "%s", v);
        else if (!strcmp(t, "impl")) snprintf(j.impl, sizeof j.impl, "%s", v);
        else if (!strcmp(t, "sched")) snprintf(j.sched, sizeof j.sched, "%s", v);
        else if (!strcmp(t, "m")) j.m = atoi(v);
        else if (!strcmp(t, "n")) j.n = atoi(v);
        else if (!strcmp(t, "k")) j.k = atoi(v);
        else if (!strcmp(t, "d")) j.density = atof(v);
        else if (!strcmp(t, "threads")) j.threads = atoi(v);
        else if (!strcmp(t, "tile")) j.tile = atoi(v);
        else if (!strcmp(t, "kc")) j.kc = atoi(v);
        else if (!strcmp(t, "mc")) j.mc = atoi(v);
        else if (!strcmp(t, "block")) j.block = atoi(v);
        else if (!strcmp(t, "reps")) j.reps = atoi(v);
        else if (!strcmp(t, "size")) j.size = strtoull(v, NULL, 10);
        else { fprintf(stderr, "unknown job key %s\n", t); exit(2); }
    }
    return j;
}

// ---- cached operands (regenerated only when the shape changes) ------------------------------
static struct { int m, n; double d; char s[10]; Csr A; float *D; } MA;
static struct { int rows, cols; float *p; } MB;
static float *MC, *MBcol;  // MBcol: the same B stored column-major
static int MBcol_rows, MBcol_cols;
static size_t MC_cap;

static void need_a(const Job *j, int dense) {
    if (MA.m != j->m || MA.n != j->n || MA.d != j->density || strcmp(MA.s, j->structure)) {
        if (MA.A.row_ptr) csr_free(&MA.A);
        free(MA.D); MA.D = NULL;
        MA.A = csr_generate(j->m, j->n, j->density, j->structure, 1234);
        MA.m = j->m; MA.n = j->n; MA.d = j->density; strcpy(MA.s, j->structure);
    }
    if (dense && !MA.D) {
        MA.D = xalloc((size_t)j->m * j->n * sizeof(float));
        csr_to_dense(&MA.A, MA.D);
    }
}
static void need_bc(const Job *j) {
    if (MB.rows != j->n || MB.cols != j->k) {
        free(MB.p);
        MB.p = dense_random(j->n, j->k, 99);
        MB.rows = j->n; MB.cols = j->k;
    }
    size_t floats = (size_t)j->m * j->k;
    if (floats > MC_cap) { free(MC); MC = xalloc(floats * sizeof(float)); MC_cap = floats; }
}

static void need_bcol(const Job *j) {
    if (MBcol_rows == j->n && MBcol_cols == j->k) return;
    free(MBcol);
    MBcol = xalloc((size_t)j->n * j->k * sizeof(float));
    for (int i = 0; i < j->n; i++)
        for (int c = 0; c < j->k; c++) MBcol[(size_t)c * j->n + i] = MB.p[(size_t)i * j->k + c];
    MBcol_rows = j->n; MBcol_cols = j->k;
}

// ---- bandwidth and peak kernels --------------------------------------------------------------
typedef struct { float *a, *b, *c; size_t chunk; long iters; float sink[64]; } MemCtx;

static void read_task(void *c, int t, int w) {
    MemCtx *x = c;
    const float *p = x->a + (size_t)t * x->chunk;
    float32x4_t s[8];
    for (int u = 0; u < 8; u++) s[u] = vdupq_n_f32(0.f);
    for (long r = 0; r < x->iters; r++) {
        for (size_t i = 0; i + 32 <= x->chunk; i += 32)
#pragma unroll
            for (int u = 0; u < 8; u++) s[u] = vaddq_f32(s[u], vld1q_f32(p + i + 4 * u));
        __asm__ volatile("" ::: "memory");
    }
    for (int u = 1; u < 8; u++) s[0] = vaddq_f32(s[0], s[u]);
    x->sink[w] += vaddvq_f32(s[0]);
}
static void triad_task(void *c, int t, int w) {
    (void)w;
    MemCtx *x = c;
    size_t o = (size_t)t * x->chunk;
    float *a = x->a + o;
    const float *b = x->b + o, *d = x->c + o;
    for (long r = 0; r < x->iters; r++) {
        for (size_t i = 0; i < x->chunk; i++) a[i] = b[i] + 3.0f * d[i];
        __asm__ volatile("" ::: "memory");
    }
}
static void fma_task(void *c, int t, int w) {
    (void)t; (void)w;
    MemCtx *x = c;
    if (x->chunk) fma_vector(x->iters); else fma_scalar(x->iters);
}

// ---- one operation ------------------------------------------------------------------------
typedef struct {
    Job j;
    MemCtx mem;
    int ntasks;
    double flops, bytes;
    DenseOpts dense;
    SparseOpts sparse;
} Op;

static void run_once(Op *o) {
    Job *j = &o->j;
    if (!strcmp(j->op, "dense")) {
        dense_multiply(MA.D, MB.p, MC, j->m, j->n, j->k, o->dense);
    } else if (!strcmp(j->op, "sparse")) {
        sparse_multiply(&MA.A, o->sparse.impl == SP_COLMAJOR ? MBcol : MB.p, MC, j->k, o->sparse);
    } else if (!strcmp(j->op, "ikj")) {
        if (!strcmp(j->impl, "simd")) gemm_ikj_simd(j->n, j->k, MA.D, MB.p, MC, 0, j->m);
        else gemm_ikj(j->m, j->n, j->k, MA.D, MB.p, MC, 0, j->m);
    } else if (!strcmp(j->op, "ijk")) {
        gemm_naive_ijk(j->m, j->n, j->k, MA.D, MB.p, MC, 0, j->m);
    } else if (!strcmp(j->op, "blas")) {
        cblas_sgemm(CblasRowMajor, CblasNoTrans, CblasNoTrans, j->m, j->k, j->n, 1.f, MA.D, j->n, MB.p, j->k, 0.f, MC, j->k);
    } else if (!strcmp(j->op, "conv")) {
        Csr c = csr_from_dense(MA.D, j->m, j->n, j->threads > 1);
        if (c.nnz != MA.A.nnz) { fprintf(stderr, "conversion lost nonzeros\n"); exit(3); }
        csr_free(&c);
    } else if (!strcmp(j->op, "read")) {
        pool_run(read_task, &o->mem, o->ntasks, 1);
    } else if (!strcmp(j->op, "triad")) {
        pool_run(triad_task, &o->mem, o->ntasks, 1);
    } else if (!strcmp(j->op, "fma")) {
        pool_run(fma_task, &o->mem, o->ntasks, 1);
    } else {
        fprintf(stderr, "unknown op %s\n", j->op);
        exit(2);
    }
}

static void setup(Op *o) {
    Job *j = &o->j;
    o->dense = (DenseOpts){ .simd = !strcmp(j->impl, "simd"), .kc = j->kc, .mc = j->mc,
                            .sched = !strcmp(j->sched, "rows") ? SCHED_ROWS : SCHED_DYNAMIC,
                            .block = j->block };
    o->sparse = (SparseOpts){ .impl = !strcmp(j->impl, "scalar") ? SP_SCALAR : !strcmp(j->impl, "gather") ? SP_GATHER
                                      : !strcmp(j->impl, "colmajor") ? SP_COLMAJOR : SP_SIMD,
                              .tile = j->tile,
                              .sched = !strcmp(j->sched, "rows") ? SCHED_ROWS : !strcmp(j->sched, "nnz") ? SCHED_NNZ : SCHED_DYNAMIC };
    if (!strcmp(j->op, "dense") || !strcmp(j->op, "blas") || !strcmp(j->op, "ikj") || !strcmp(j->op, "ijk")) {
        need_a(j, 1); need_bc(j);
        o->flops = 2.0 * j->m * j->n * j->k;
    } else if (!strcmp(j->op, "sparse")) {
        need_a(j, 0); need_bc(j);
        if (o->sparse.impl == SP_COLMAJOR) need_bcol(j);
        o->flops = 2.0 * (double)MA.A.nnz * j->k;
    } else if (!strcmp(j->op, "conv")) {
        need_a(j, 1);
    } else if (!strcmp(j->op, "read") || !strcmp(j->op, "triad")) {
        // size = total bytes of one array, split into chunks handed out dynamically
        size_t floats = j->size / 4;
        o->ntasks = j->threads == 1 ? 1 : j->threads * 8;
        o->mem.chunk = floats / o->ntasks / 32 * 32;
        floats = o->mem.chunk * o->ntasks;
        o->mem.iters = (long)(((size_t)256 << 20) / (floats * 4));  // about 256 MB per operation
        if (o->mem.iters < 1) o->mem.iters = 1;
        int triad = !strcmp(j->op, "triad");
        o->mem.a = dense_random((int)floats, 1, 1);
        if (triad) { o->mem.b = dense_random((int)floats, 1, 2); o->mem.c = dense_random((int)floats, 1, 3); }
        o->bytes = (double)floats * 4 * (triad ? 3 : 1) * o->mem.iters;
        o->flops = triad ? 2.0 * floats * o->mem.iters : 0;
    } else if (!strcmp(j->op, "fma")) {
        o->ntasks = j->threads == 1 ? 1 : j->threads * 16;
        o->mem.chunk = !strcmp(j->impl, "simd");
        o->mem.iters = 200000;
        o->flops = (double)o->ntasks * o->mem.iters * FMA_REPEAT * FMA_ACC * (o->mem.chunk ? 8 : 2);
    }
}

static double checksum(const Job *j) {
    if (strcmp(j->op, "dense") && strcmp(j->op, "sparse") && strcmp(j->op, "ikj") && strcmp(j->op, "ijk") && strcmp(j->op, "blas"))
        return 0;
    size_t total = (size_t)j->m * j->k;
    double s = 0;
    for (size_t i = 0; i < total; i++) s += MC[i];
    return s;
}

int main(int argc, char **argv) {
    if (argc != 4) { fprintf(stderr, "usage: bench <jobs.txt> <out.csv> <round>\n"); return 2; }
    struct stat st;
    if (stat("/tmp/ecse4320-bench.lock", &st) != 0) { fprintf(stderr, "refusing to measure without the benchmark lock\n"); return 2; }
    FILE *in = fopen(argv[1], "r");
    if (!in) { perror(argv[1]); return 2; }
    int fresh = stat(argv[2], &st) != 0;
    FILE *out = fopen(argv[2], "a");
    if (!out) { perror(argv[2]); return 2; }
    if (fresh)
        fprintf(out, "exp,op,m,n,k,density,struct,threads,impl,tile,sched,kc,mc,size,round,rep,nnz,ns,calls,flops,bytes,"
                     "instructions,cycles,super_share,cpu_ns,thermal,checksum,block\n");
    int thermal_token = 0;
    notify_register_check("com.apple.system.thermalpressurelevel", &thermal_token);
    qos_interactive();
    char line[512];
    int round = atoi(argv[3]), threads = 1;
    pool_start(1);
    while (fgets(line, sizeof line, in)) {
        if (line[0] == '#' || line[0] == '\n') continue;
        Op o = { .j = parse(line) };
        Job *j = &o.j;
        if (j->threads != threads) { pool_stop(); pool_start(j->threads); threads = j->threads; }
        setup(&o);
        run_once(&o);  // warm-up, also first-touches the output
        uint64_t t0 = now_ns();
        run_once(&o);
        uint64_t one = now_ns() - t0;
        long calls = one >= MIN_SAMPLE_NS ? 1 : (long)(MIN_SAMPLE_NS / (one + 1)) + 1;
        for (int rep = 0; rep < j->reps; rep++) {
            pool_counts_reset();
            t0 = now_ns();
            for (long c = 0; c < calls; c++) run_once(&o);
            double ns = (double)(now_ns() - t0) / (double)calls;
            PoolCounts pc = pool_counts();
            uint64_t thermal = 0;
            notify_get_state(thermal_token, &thermal);
            fprintf(out, "%s,%s,%d,%d,%d,%.6g,%s,%d,%s,%d,%s,%d,%d,%zu,%d,%d,%lld,%.1f,%ld,%.6g,%.6g,%.6g,%.6g,%.4f,%.6g,%llu,%.8g,%d\n",
                    j->exp, j->op, j->m, j->n, j->k, j->density, j->structure, j->threads, j->impl, j->tile, j->sched, j->kc, j->mc,
                    j->size, round, rep, (long long)(j->m ? MA.A.nnz : 0), ns, calls, o.flops, o.bytes,
                    pc.instructions / calls, pc.cycles / calls, pc.cycles > 0 ? pc.super_cycles / pc.cycles : 0, pc.cpu_ns / calls,
                    (unsigned long long)thermal, checksum(j), j->block);
        }
        fflush(out);
        free(o.mem.a); free(o.mem.b); free(o.mem.c);
    }
    pool_stop();
    fclose(in);
    fclose(out);
    return 0;
}
