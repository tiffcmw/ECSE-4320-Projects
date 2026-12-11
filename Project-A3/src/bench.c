// Benchmark runner. Usage: bench <jobs.txt> <out.csv> <round>
// Each line of a job file is one configuration (key=value tokens); all lines of a file have the
// same op. Key generation, filter construction (except in op=build) and warm-up are untimed.
#include "filters.h"
#include <math.h>
#include <notify.h>
#include <sys/stat.h>

#define QUERIES (1u << 21)     // lookups in one throughput sample
#define LAT_LOOKUPS (1u << 20)  // lookups in one latency sample

typedef struct {
    char op[12], filter[12];
    size_t n, slots, neg;
    int w, k, block, reps, share, batch, trial, unsafe, nfail;
    double bpk, load, target;
} Job;

static FILE *out;
static int cur_round, thermal_token;

static int thermal(void) {
    uint64_t t = 0;
    notify_get_state(thermal_token, &t);
    return (int)t;
}

static Job parse(char *line) {
    Job j = { .w = 8, .k = 8, .block = 512, .reps = 3, .batch = 64, .bpk = 10, .load = 0.95, .n = 1000000, .neg = 2000000 };
    strcpy(j.filter, "bloom");
    for (char *t = strtok(line, " \n"); t; t = strtok(NULL, " \n")) {
        char *v = strchr(t, '=');
        if (!v) continue;
        *v++ = 0;
        if (!strcmp(t, "op")) snprintf(j.op, sizeof j.op, "%s", v);
        else if (!strcmp(t, "filter")) snprintf(j.filter, sizeof j.filter, "%s", v);
        else if (!strcmp(t, "n")) j.n = strtoull(v, NULL, 10);
        else if (!strcmp(t, "slots")) j.slots = strtoull(v, NULL, 10);
        else if (!strcmp(t, "neg")) j.neg = strtoull(v, NULL, 10);
        else if (!strcmp(t, "w")) j.w = atoi(v);
        else if (!strcmp(t, "k")) j.k = atoi(v);
        else if (!strcmp(t, "block")) j.block = atoi(v);
        else if (!strcmp(t, "reps")) j.reps = atoi(v);
        else if (!strcmp(t, "share")) j.share = atoi(v);
        else if (!strcmp(t, "batch")) j.batch = atoi(v);
        else if (!strcmp(t, "trial")) j.trial = atoi(v);
        else if (!strcmp(t, "unsafe")) j.unsafe = atoi(v);
        else if (!strcmp(t, "nfail")) j.nfail = atoi(v);
        else if (!strcmp(t, "bpk")) j.bpk = atof(v);
        else if (!strcmp(t, "load")) j.load = atof(v);
        else if (!strcmp(t, "target")) j.target = atof(v);
        else { fprintf(stderr, "unknown job key %s\n", t); exit(2); }
    }
    return j;
}

// ============================ a built filter of any kind ====================================
typedef struct {
    int kind;  // 0 Bloom, 1 XOR, 2 cuckoo, 3 branch-free Bloom, 4 branch-free cuckoo (same structures)
    Bloom bloom;
    Xor xor_;
    Cuckoo cuckoo;
    size_t n, stored, bytes, failures;
    int attempts;
    uint64_t *failed;  // ids whose cuckoo insert failed, ascending
    double build_ns;
    char tag[96];
} Filter;

static void filter_free(Filter *f) {
    if (!f->tag[0]) return;
    if (f->kind == 0 || f->kind == 3) bloom_free(&f->bloom);
    else if (f->kind == 1) xor_free(&f->xor_);
    else cuckoo_free(&f->cuckoo);
    free(f->failed);
    memset(f, 0, sizeof *f);
}

// Builds over the keys of ids 0..n-1. Only the construction itself is inside build_ns.
static void filter_build(Filter *f, const Job *j, uint64_t seed) {
    char tag[96];
    snprintf(tag, sizeof tag, "%s %zu %d %d %d %.4f %.4f %llu", j->filter, j->n, j->w, j->k, j->block, j->bpk, j->load, (unsigned long long)seed);
    if (!strcmp(tag, f->tag)) return;
    filter_free(f);
    snprintf(f->tag, sizeof f->tag, "%s", tag);
    size_t n = j->n;
    f->n = f->stored = n;
    f->attempts = 1;
    uint64_t *keys = xalloc(n * 8);
    for (size_t i = 0; i < n; i++) keys[i] = key_of(i);
    uint64_t t0;
    if (!strncmp(j->filter, "bloom", 5)) {
        f->kind = strcmp(j->filter, "bloomflat") ? 0 : 3;
        bloom_init(&f->bloom, n, j->bpk, j->k, j->block, seed);
        memset(f->bloom.w, 0, f->bloom.bytes);
        t0 = now_ns();
        for (size_t i = 0; i < n; i++) bloom_insert(&f->bloom, keys[i]);
        f->build_ns = (double)(now_ns() - t0);
        f->bytes = f->bloom.bytes;
    } else if (!strcmp(j->filter, "xor")) {
        f->kind = 1;
        t0 = now_ns();
        if (xor_build(&f->xor_, keys, n, j->w, seed, 100) != 0) { fprintf(stderr, "xor build failed\n"); exit(2); }
        f->build_ns = (double)(now_ns() - t0);
        f->bytes = f->xor_.bytes;
        f->attempts = f->xor_.attempts;
    } else {
        f->kind = strcmp(j->filter, "cuckooflat") ? 2 : 4;
        cuckoo_init(&f->cuckoo, (size_t)ceil((double)n / j->load), j->w, seed);
        f->failed = xalloc(8 * (n / 10 + 16));
        size_t cap = n / 10 + 16;
        t0 = now_ns();
        for (size_t i = 0; i < n; i++)
            if (cuckoo_insert(&f->cuckoo, keys[i]) < 0) {
                if (f->failures >= cap) { fprintf(stderr, "too many cuckoo insert failures\n"); exit(2); }
                f->failed[f->failures++] = i;
            }
        f->build_ns = (double)(now_ns() - t0);
        f->bytes = f->cuckoo.bytes;
        f->stored = n - f->failures;
    }
    free(keys);
}

static int was_stored(const Filter *f, uint64_t id) {
    size_t lo = 0, hi = f->failures;
    while (lo < hi) {
        size_t mid = (lo + hi) / 2;
        if (f->failed[mid] < id) lo = mid + 1; else hi = mid;
    }
    return !(lo < f->failures && f->failed[lo] == id);
}

// ============================ lookup loops ==================================================
// One throughput loop and one latency loop per filter, so that the query is inlined.
// The latency loop puts a full barrier after every lookup so that lookups cannot overlap, and
// times groups of `batch` lookups: the clock tick (41.7 ns) is far longer than one lookup.
#define LOOPS(NAME, TYPE, EXPR)                                                                        \
    __attribute__((unused)) static uint64_t count_##NAME(const TYPE *f, const uint64_t *q, size_t n) {                         \
        uint64_t hits = 0;                                                                             \
        for (size_t i = 0; i < n; i++) { uint64_t key = q[i]; hits += (uint64_t)(EXPR); }              \
        return hits;                                                                                   \
    }                                                                                                  \
    static uint64_t lat_##NAME(const TYPE *f, const uint64_t *q, size_t batches, int batch, uint32_t *ticks) { \
        uint64_t hits = 0;                                                                             \
        for (size_t b = 0; b < batches; b++) {                                                         \
            const uint64_t *p = q + b * (size_t)batch;                                                 \
            uint64_t t0 = mach_absolute_time();                                                        \
            for (int i = 0; i < batch; i++) {                                                          \
                uint64_t key = p[i];                                                                   \
                hits += (uint64_t)(EXPR);                                                              \
                __asm__ volatile("dsb ish\n\tisb" ::: "memory");                                       \
            }                                                                                          \
            ticks[b] = (uint32_t)(mach_absolute_time() - t0);                                          \
        }                                                                                              \
        return hits;                                                                                   \
    }
LOOPS(bloom, Bloom, bloom_contains(f, key))
LOOPS(xor, Xor, xor_contains(f, key))
LOOPS(cuckoo, Cuckoo, cuckoo_contains(f, key))
LOOPS(bloomflat, Bloom, bloom_contains_flat(f, key))
LOOPS(cuckooflat, Cuckoo, cuckoo_contains_flat(f, key))
LOOPS(none, Bloom, hash64(key, f->seed) & 1)  // loop overhead: hash only, no filter memory

static uint64_t count_hits(const Filter *f, const uint64_t *q, size_t n) {
    switch (f->kind) {
        case 0: return count_bloom(&f->bloom, q, n);
        case 1: return count_xor(&f->xor_, q, n);
        case 2: return count_cuckoo(&f->cuckoo, q, n);
        case 3: return count_bloomflat(&f->bloom, q, n);
        default: return count_cuckooflat(&f->cuckoo, q, n);
    }
}
static uint64_t run_lat(const Filter *f, const uint64_t *q, size_t batches, int batch, uint32_t *ticks) {
    switch (f->kind) {
        case 0: return lat_bloom(&f->bloom, q, batches, batch, ticks);
        case 1: return lat_xor(&f->xor_, q, batches, batch, ticks);
        case 2: return lat_cuckoo(&f->cuckoo, q, batches, batch, ticks);
        case 3: return lat_bloomflat(&f->bloom, q, batches, batch, ticks);
        default: return lat_cuckooflat(&f->cuckoo, q, batches, batch, ticks);
    }
}

static int cmp_u32(const void *a, const void *b) {
    uint32_t x = *(const uint32_t *)a, y = *(const uint32_t *)b;
    return x < y ? -1 : x > y;
}
typedef struct { double mean, p50, p95, p99, p999; } Pct;
// percentiles of (batch time / batch), in ns per lookup
static Pct percentiles(uint32_t *ticks, size_t n, int batch) {
    double sum = 0, unit = tick_ns() / batch;
    for (size_t i = 0; i < n; i++) sum += ticks[i];
    qsort(ticks, n, 4, cmp_u32);
    Pct p = { sum / (double)n * unit, ticks[n / 2] * unit, ticks[(size_t)(0.95 * (double)n)] * unit,
              ticks[(size_t)(0.99 * (double)n)] * unit, ticks[(size_t)(0.999 * (double)n)] * unit };
    return p;
}

// share percent of the queries are negative; positives are uniform over the stored keys
static size_t make_queries(const Filter *f, int share, uint64_t seed, uint64_t *q, size_t n) {
    Rng r = { seed };
    size_t positives = 0;
    for (size_t i = 0; i < n; i++) {
        if (rng_below(&r, 100) < (uint64_t)share) q[i] = key_of(NEG_BASE + rng_next(&r) % (1ULL << 38));
        else {
            uint64_t id;
            do id = rng_below(&r, f->n); while (!was_stored(f, id));
            q[i] = key_of(id);
            positives++;
        }
    }
    return positives;
}

// ============================ operations ====================================================
static void op_lookup(const Job *j) {
    static Filter f;
    static uint64_t *q;
    static uint32_t *ticks;
    if (!q) { q = xalloc((size_t)QUERIES * 8); ticks = xalloc((size_t)LAT_LOOKUPS * 4); }
    filter_build(&f, j, 7000 + (uint64_t)cur_round);
    size_t positives = make_queries(&f, j->share, 99 + (uint64_t)cur_round, q, QUERIES);
    // verification pass (untimed): every positive query must be reported
    Rng r = { 5 };
    size_t fn = 0;
    for (int i = 0; i < 200000; i++) {
        uint64_t id = rng_below(&r, f.n);
        if (was_stored(&f, id)) { uint64_t key = key_of(id); fn += !count_hits(&f, &key, 1); }
    }
    uint64_t hits = count_hits(&f, q, QUERIES);  // warm-up
    size_t batches = LAT_LOOKUPS / (size_t)j->batch;
    run_lat(&f, q, batches, j->batch, ticks);
    for (int rep = 0; rep < j->reps; rep++) {
        Counts a = read_counts();
        uint64_t t0 = mach_absolute_time();
        uint64_t h = count_hits(&f, q, QUERIES);
        uint64_t t1 = mach_absolute_time();
        Counts b = read_counts();
        if (h != hits || h < positives) { fprintf(stderr, "hit count wrong: %llu positives %zu\n", (unsigned long long)h, positives); exit(2); }
        double ins = 0, cyc = 0, super = 0;
        for (int l = 0; l < 2; l++) {
            ins += (double)(b.level[l].instructions - a.level[l].instructions);
            cyc += (double)(b.level[l].cycles - a.level[l].cycles);
            if (l == 0) super = (double)(b.level[l].cycles - a.level[l].cycles);
        }
        // latency and the loop's own overhead, on a different part of the stream each repetition
        const uint64_t *lq = q + (size_t)(rep % 2) * (QUERIES - LAT_LOOKUPS);
        run_lat(&f, lq, batches, j->batch, ticks);
        Pct p = percentiles(ticks, batches, j->batch);
        lat_none(&f.bloom, lq, batches, j->batch, ticks);
        Pct o = percentiles(ticks, batches, j->batch);
        run_lat(&f, lq, LAT_LOOKUPS / 16, 16, ticks);
        Pct s = percentiles(ticks, LAT_LOOKUPS / 16, 16);
        fprintf(out, "%s,%zu,%d,%d,%d,%.4f,%.4f,%d,%d,%d,%d,%zu,%zu,%zu,%zu,%.4f,%.4f,%.4f,%.4f,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f,%d\n",
                j->filter, j->n, j->w, j->k, j->block, j->bpk, j->load, j->share, j->batch, cur_round, rep,
                f.bytes, f.stored, f.failures, fn, (double)(t1 - t0) * tick_ns() / QUERIES, ins / QUERIES, cyc / QUERIES,
                cyc > 0 ? super / cyc : 0, p.mean, p.p50, p.p95, p.p99, p.p999, o.p50, s.p50, s.p95, s.p99, thermal());
    }
}

static size_t count_false_negatives(const Filter *f) {
    size_t fn = 0;
    for (size_t i = 0; i < f->n; i++)
        if (was_stored(f, i)) { uint64_t key = key_of(i); fn += !count_hits(f, &key, 1); }
    return fn;
}
// independent negatives: ids far from the stored ones, a different range for every seed
static size_t count_false_positives(const Filter *f, size_t neg, uint64_t seed) {
    enum { CHUNK = 4096 };
    uint64_t q[CHUNK];
    size_t fp = 0;
    for (size_t done = 0; done < neg; done += CHUNK) {
        size_t m = neg - done < CHUNK ? neg - done : CHUNK;
        for (size_t i = 0; i < m; i++) q[i] = key_of(NEG_BASE + (seed << 32) + done + i);
        fp += count_hits(f, q, m);
    }
    return fp;
}

static void op_fpr(const Job *j) {
    Filter f = {0};
    filter_build(&f, j, 200 + (uint64_t)j->trial);  // calibration used seed 100
    size_t fn = count_false_negatives(&f), fp = count_false_positives(&f, j->neg, (uint64_t)j->trial + 1);
    fprintf(out, "%s,%zu,%d,%d,%d,%.4f,%.4f,%d,%zu,%zu,%zu,%zu,%zu,%zu,%d\n", j->filter, j->n, j->w, j->k, j->block, j->bpk,
            j->load, j->trial, f.bytes, f.stored, f.failures, fn, fp, j->neg, f.attempts);
    filter_free(&f);
}

// For each k find the fewest bits per key whose measured FPR is at most the target.
static void op_calib(const Job *j) {
    int guess = (int)lround(-log(j->target) / log(2.0));
    double best_c = 1e9;
    int best_k = 0;
    for (int k = guess - 3 > 1 ? guess - 3 : 1; k <= guess + 2; k++) {
        double lo = 3, hi = 40;
        for (int it = 0; it < 11; it++) {
            double c = (lo + hi) / 2;
            Job b = *j;
            b.k = k;
            b.bpk = c;
            Filter f = {0};
            filter_build(&f, &b, 100);
            double fpr = (double)count_false_positives(&f, j->neg, 77) / (double)j->neg;
            fprintf(out, "%g,%zu,%d,%d,%.5f,%.8f,0\n", j->target, j->n, j->block, k, c, fpr);
            filter_free(&f);
            if (fpr <= j->target) hi = c; else lo = c;
        }
        if (hi < best_c) { best_c = hi; best_k = k; }
    }
    fprintf(out, "%g,%zu,%d,%d,%.5f,0,1\n", j->target, j->n, j->block, best_k, best_c);
}

static void op_build(const Job *j) {
    for (int rep = 0; rep < j->reps; rep++) {
        Filter f = {0};
        filter_build(&f, j, 500 + (uint64_t)cur_round * 10 + (uint64_t)rep);
        fprintf(out, "%s,%zu,%d,%d,%d,%.4f,%.4f,%d,%d,%.4f,%d,%zu,%zu,%d\n", j->filter, j->n, j->w, j->k, j->block, j->bpk,
                j->load, cur_round, rep, f.build_ns / (double)j->n, f.attempts, f.failures, f.bytes, thermal());
        filter_free(&f);
    }
}

// ---- cuckoo under load --------------------------------------------------------------------
typedef struct {
    Cuckoo c;
    uint64_t *live;  // ids currently stored
    size_t nlive, cap;
    uint64_t next_id;
} Table;

static void table_init(Table *t, size_t slots, int f, uint64_t seed) {
    memset(t, 0, sizeof *t);
    cuckoo_init(&t->c, slots, f, seed);
    t->cap = 4 * (size_t)t->c.m;
    t->live = xalloc(8 * (t->cap + 8));
    t->next_id = seed << 32;
}
static int table_add(Table *t, uint64_t id) {
    int k = cuckoo_insert(&t->c, key_of(id));
    if (k >= 0) t->live[t->nlive++] = id;
    return k;
}
// untimed fill; gives up after 300 failures in a row
static void table_fill(Table *t, size_t count) {
    for (int bad = 0; t->nlive < count && bad < 300;) bad = table_add(t, t->next_id++) < 0 ? bad + 1 : 0;
}
static size_t table_false_negatives(const Table *t) {
    size_t fn = 0;
    for (size_t i = 0; i < t->nlive; i++) fn += !cuckoo_contains(&t->c, key_of(t->live[i]));
    return fn;
}
static void table_free(Table *t) { cuckoo_free(&t->c); free(t->live); }

static void op_dyn(const Job *j) {
    static const double loads[] = { 0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.85, 0.9, 0.92, 0.94, 0.95, 0.96, 0.97 };
    Table t;
    table_init(&t, j->slots, j->w, 1 + (uint64_t)j->trial);
    size_t win = t.cap / 100, nl = sizeof loads / sizeof loads[0];
    uint64_t *keys = xalloc(win * 8), *ids = xalloc(win * 8);
    uint32_t *kicks = xalloc(win * 4);
    Rng r = { 17 + (uint64_t)j->trial };
    for (size_t p = 0; p < nl; p++) {
        size_t target = (size_t)(loads[p] * (double)t.cap);
        table_fill(&t, target - win);
        size_t before = t.nlive;
        // insert window: new keys, from load - 1% to load
        for (size_t i = 0; i < win; i++) { ids[i] = t.next_id++; keys[i] = key_of(ids[i]); }
        uint64_t t0 = mach_absolute_time();
        for (size_t i = 0; i < win; i++) kicks[i] = (uint32_t)cuckoo_insert(&t.c, keys[i]);
        double ins_ns = (double)(mach_absolute_time() - t0) * tick_ns() / (double)win;
        size_t failures = 0;
        double sum = 0;
        for (size_t i = 0; i < win; i++) {
            if (kicks[i] == (uint32_t)-1) { failures++; kicks[i] = CUCKOO_MAX_KICKS; }
            else t.live[t.nlive++] = ids[i];
            sum += kicks[i];
        }
        size_t after = t.nlive;
        qsort(kicks, win, 4, cmp_u32);
        // delete window: random stored keys, at the same load; then put them back
        size_t ndel = win < t.nlive ? win : t.nlive;
        for (size_t i = 0; i < ndel; i++) {
            size_t x = rng_below(&r, t.nlive);
            ids[i] = t.live[x];
            keys[i] = key_of(ids[i]);
            t.live[x] = t.live[--t.nlive];
        }
        size_t removed = 0;
        t0 = mach_absolute_time();
        for (size_t i = 0; i < ndel; i++) removed += (size_t)cuckoo_delete(&t.c, keys[i]);
        double del_ns = (double)(mach_absolute_time() - t0) * tick_ns() / (double)ndel;
        size_t fn = table_false_negatives(&t);  // every key still stored must be found
        size_t lost = 0;
        for (size_t i = 0; i < ndel; i++) lost += table_add(&t, ids[i]) < 0;
        fprintf(out, "%zu,%d,%d,%d,%.2f,%.5f,%.5f,%zu,%zu,%.3f,%.3f,%u,%u,%.3f,%zu,%zu,%zu,%zu,%d\n", t.cap, j->w, j->trial, cur_round,
                loads[p], (double)before / (double)t.cap, (double)after / (double)t.cap, win, failures, ins_ns, sum / (double)win,
                kicks[(size_t)(0.99 * (double)win)], kicks[win - 1], del_ns, ndel, removed, fn, lost, thermal());
        if (removed != ndel) { fprintf(stderr, "delete of a stored key failed\n"); exit(2); }
    }
    free(keys); free(ids); free(kicks);
    table_free(&t);
}

static void op_maxload(const Job *j) {
    Table t;
    table_init(&t, j->slots, j->w, 100 + (uint64_t)j->trial);
    double kicks = 0;
    size_t attempts = 0;
    for (;;) {
        int k = table_add(&t, t.next_id++);
        attempts++;
        if (k < 0) break;
        kicks += k;
    }
    double first = (double)t.nlive / (double)t.cap;
    fprintf(out, "%zu,%d,%d,%.5f,%.4f,%zu\n", t.cap, j->w, j->trial, first, kicks / (double)attempts, table_false_negatives(&t));
    table_free(&t);
}

// Fill until nfail inserts have failed, with rollback (unsafe=0) or dropping the victim (1).
static void op_drop(const Job *j) {
    Table t;
    table_init(&t, j->slots, j->w, 200 + (uint64_t)j->trial);
    t.c.unsafe_drop = j->unsafe;
    int failed = 0;
    while (failed < j->nfail) failed += table_add(&t, t.next_id++) < 0;
    fprintf(out, "%zu,%d,%d,%d,%d,%zu,%zu\n", t.cap, j->w, j->trial, j->unsafe, j->nfail, t.nlive, table_false_negatives(&t));
    table_free(&t);
}

// Misuse: delete keys that were never inserted and count what that does to stored keys.
static void op_baddelete(const Job *j) {
    Table t;
    table_init(&t, j->slots, j->w, 300 + (uint64_t)j->trial);
    table_fill(&t, (size_t)(j->load * (double)t.cap));
    size_t removed = 0;
    for (size_t i = 0; i < j->neg; i++) removed += (size_t)cuckoo_delete(&t.c, key_of(NEG_BASE + i));
    fprintf(out, "%zu,%d,%d,%.2f,%zu,%zu,%zu,%zu\n", t.cap, j->w, j->trial, j->load, j->neg, removed, t.nlive, table_false_negatives(&t));
    table_free(&t);
}

// Blocked Bloom as it fills past its design size n: insert cost, FPR, false negatives.
static void op_bloomfill(const Job *j) {
    static const double fill[] = { 0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0 };
    Bloom f;
    bloom_init(&f, j->n, j->bpk, j->k, j->block, 40 + (uint64_t)j->trial);
    memset(f.w, 0, f.bytes);
    size_t have = 0, win = j->n / 100;
    uint64_t *keys = xalloc(win * 8);
    for (int p = 0; p < 7; p++) {
        size_t target = (size_t)(fill[p] * (double)j->n);
        while (have < target - win) bloom_insert(&f, key_of(have++));
        for (size_t i = 0; i < win; i++) keys[i] = key_of(have + i);
        uint64_t t0 = mach_absolute_time();
        for (size_t i = 0; i < win; i++) bloom_insert(&f, keys[i]);
        double ns = (double)(mach_absolute_time() - t0) * tick_ns() / (double)win;
        have += win;
        size_t fp = 0, fn = 0;
        for (size_t i = 0; i < j->neg; i++) fp += (size_t)bloom_contains(&f, key_of(NEG_BASE + i));
        for (size_t i = 0; i < have; i += 7) fn += !bloom_contains(&f, key_of(i));
        fprintf(out, "%zu,%.4f,%d,%d,%d,%.2f,%.3f,%zu,%zu,%zu,%d\n", j->n, j->bpk, j->k, j->trial, cur_round, fill[p], ns, fp, j->neg, fn, thermal());
    }
    free(keys);
    bloom_free(&f);
}

static const struct { const char *op, *header; void (*run)(const Job *); } OPS[] = {
    { "lookup", "filter,n,w,k,block,bpk,load,share,batch,round,rep,bytes,stored,failures,false_neg,ns_per_lookup,instructions,cycles,super_share,"
                "lat_mean,lat_p50,lat_p95,lat_p99,lat_p999,overhead_p50,b16_p50,b16_p95,b16_p99,thermal", op_lookup },
    { "fpr", "filter,n,w,k,block,bpk,load,trial,bytes,stored,failures,false_neg,false_pos,negatives,attempts", op_fpr },
    { "calib", "target,n,block,k,bpk,fpr,chosen", op_calib },
    { "build", "filter,n,w,k,block,bpk,load,round,rep,ns_per_key,attempts,failures,bytes,thermal", op_build },
    { "dyn", "slots,w,trial,round,target_load,load_before,load_after,attempts,failures,insert_ns,kicks_mean,kicks_p99,kicks_max,"
             "delete_ns,deletes,removed,false_neg,reinsert_lost,thermal", op_dyn },
    { "maxload", "slots,w,trial,first_failure_load,kicks_mean,false_neg", op_maxload },
    { "drop", "slots,w,trial,unsafe,nfail,stored,false_neg", op_drop },
    { "baddelete", "slots,w,trial,load,deletes_tried,removed,stored,false_neg", op_baddelete },
    { "bloomfill", "n,bpk,k,trial,round,fill,insert_ns,false_pos,negatives,false_neg,thermal", op_bloomfill },
};

int main(int argc, char **argv) {
    if (argc != 4) { fprintf(stderr, "usage: bench <jobs.txt> <out.csv> <round>\n"); return 2; }
    struct stat st;
    if (stat("/tmp/ecse4320-bench.lock", &st) != 0) { fprintf(stderr, "refusing to measure without the benchmark lock\n"); return 2; }
    FILE *in = fopen(argv[1], "r");
    if (!in) { perror(argv[1]); return 2; }
    int fresh = stat(argv[2], &st) != 0;
    out = fopen(argv[2], "a");
    if (!out) { perror(argv[2]); return 2; }
    cur_round = atoi(argv[3]);
    notify_register_check("com.apple.system.thermalpressurelevel", &thermal_token);
    qos_interactive();
    char line[512];
    while (fgets(line, sizeof line, in)) {
        if (line[0] == '#' || line[0] == '\n') continue;
        Job j = parse(line);
        size_t o = 0, nops = sizeof OPS / sizeof OPS[0];
        while (o < nops && strcmp(OPS[o].op, j.op)) o++;
        if (o == nops) { fprintf(stderr, "unknown op %s\n", j.op); return 2; }
        if (fresh) { fprintf(out, "%s\n", OPS[o].header); fresh = 0; }
        OPS[o].run(&j);
        fflush(out);
    }
    fclose(in);
    fclose(out);
    return 0;
}
