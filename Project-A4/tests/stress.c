// Correctness tests: single-thread differential test, then randomized multithreaded stress tests
// compared with sequential reference state, with resizes happening during the run.
//   stress [seed-count] [ops-per-thread]
#include "common.h"
#include "htable.h"
#include <stdatomic.h>

static atomic_long checks, failures;
#define CHECK(cond, ...) do { atomic_fetch_add_explicit(&checks, 1, memory_order_relaxed); \
    if (!(cond) && atomic_fetch_add(&failures, 1) < 10) { printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); fflush(stdout); } } while (0)

// A value carries its key, so a torn or misplaced value is detectable.
static Value make_value(uint64_t key, uint64_t tag) { Value v = { tag, ~(tag ^ key) }; return v; }
static int value_ok(uint64_t key, Value v) { return v.b == ~(v.a ^ key); }

typedef struct {
    HTable *t;
    int id, nthreads, ops;
    uint64_t seed, keys;
    uint64_t *ref;     // disjoint test: this thread's expected value + 1 per key slot, 0 = absent
    int *net;          // shared test: inserts of new keys minus successful erases, per key
    atomic_int *stop;
    size_t base;
} Arg;

// Test A: each thread owns the keys k with k % nthreads == id. Every return value must match a
// private sequential reference, even though stripes and buckets are shared with other threads.
static void *run_disjoint(void *p) {
    Arg *a = p;
    Rng r = { a->seed * 1000003 + (uint64_t)a->id };
    for (int op = 0; op < a->ops; op++) {
        uint64_t slot = rng_below(&r, a->keys), key = slot * (uint64_t)a->nthreads + (uint64_t)a->id, kind = rng_below(&r, 10);
        if (kind < 5) {
            uint64_t tag = rng_next(&r) >> 1;
            int fresh = ht_insert(a->t, key, make_value(key, tag));
            CHECK(fresh == (a->ref[slot] == 0), "insert returned %d for key %llu", fresh, (unsigned long long)key);
            a->ref[slot] = tag + 1;
        } else if (kind < 7) {
            int gone = ht_erase(a->t, key);
            CHECK(gone == (a->ref[slot] != 0), "erase returned %d for key %llu", gone, (unsigned long long)key);
            a->ref[slot] = 0;
        } else {
            Value v;
            int found = ht_find(a->t, key, &v);
            CHECK(found == (a->ref[slot] != 0), "find returned %d for key %llu", found, (unsigned long long)key);
            if (found && a->ref[slot]) CHECK(v.a == a->ref[slot] - 1 && value_ok(key, v), "wrong value for key %llu", (unsigned long long)key);
        }
    }
    ht_thread_release();
    return NULL;
}

// Test B: all threads use the same small key set. The final state cannot be predicted, but for
// every key the successful inserts minus successful erases must be 0 or 1 and match presence.
static void *run_shared(void *p) {
    Arg *a = p;
    Rng r = { a->seed * 7919 + (uint64_t)a->id };
    for (int op = 0; op < a->ops; op++) {
        uint64_t key = rng_below(&r, a->keys), kind = rng_below(&r, 10);
        if (kind < 4) a->net[key] += ht_insert(a->t, key, make_value(key, rng_next(&r)));
        else if (kind < 7) a->net[key] -= ht_erase(a->t, key);
        else {
            Value v;
            if (ht_find(a->t, key, &v)) CHECK(value_ok(key, v), "torn or foreign value for key %llu", (unsigned long long)key);
        }
    }
    ht_thread_release();
    return NULL;
}

// Test C: size() while the table changes. Each writer inserts then erases one key of its own, so
// the true size is always between base and base + writers.
static void *run_churn(void *p) {
    Arg *a = p;
    uint64_t key = (1ULL << 40) + (uint64_t)a->id;
    for (int op = 0; op < a->ops; op++) {
        CHECK(ht_insert(a->t, key, make_value(key, 1)) == 1, "churn insert");
        CHECK(ht_erase(a->t, key) == 1, "churn erase");
    }
    ht_thread_release();
    return NULL;
}
static void *run_size_reader(void *p) {
    Arg *a = p;
    while (!atomic_load(a->stop)) {
        size_t n = ht_size(a->t);
        CHECK(n >= a->base && n <= a->base + (size_t)a->nthreads, "size %zu outside [%zu, %zu]", n, a->base, a->base + (size_t)a->nthreads);
    }
    return NULL;
}

// Test D: inserts of distinct keys grow the table while a reader watches size(), which must
// never decrease or exceed the number of keys.
static void *run_grow(void *p) {
    Arg *a = p;
    for (uint64_t i = 0; i < a->keys; i++) {
        uint64_t key = i * (uint64_t)a->nthreads + (uint64_t)a->id;
        CHECK(ht_insert(a->t, key, make_value(key, i)) == 1, "grow insert");
        uint64_t back = rng_below(&(Rng){ a->seed + i }, i + 1) * (uint64_t)a->nthreads + (uint64_t)a->id;
        Value v;
        CHECK(ht_find(a->t, back, &v) && value_ok(back, v), "key %llu lost while growing", (unsigned long long)back);
    }
    ht_thread_release();
    return NULL;
}
static void *run_monotonic_reader(void *p) {
    Arg *a = p;
    size_t last = 0, top = a->keys * (size_t)a->nthreads;
    while (!atomic_load(a->stop)) {
        size_t n = ht_size(a->t);
        CHECK(n >= last && n <= top, "size went from %zu to %zu (max %zu)", last, n, top);
        last = n;
    }
    return NULL;
}

static void spawn(pthread_t *th, void *(*fn)(void *), Arg *args, int n) {
    for (int i = 0; i < n; i++)
        if (pthread_create(&th[i], NULL, fn, &args[i]) != 0) { fprintf(stderr, "thread create failed\n"); exit(2); }
}
static void join(pthread_t *th, int n) { for (int i = 0; i < n; i++) pthread_join(th[i], NULL); }

static unsigned long total_resizes;

static void test_disjoint(unsigned locks, unsigned flags, int T, uint64_t seed, int ops) {
    enum { KEYS = 600 };
    HTable *t = ht_create(1, locks, flags);
    pthread_t th[64];
    Arg args[64];
    for (int i = 0; i < T; i++) args[i] = (Arg){ .t = t, .id = i, .nthreads = T, .ops = ops, .seed = seed, .keys = KEYS, .ref = xzalloc(KEYS * 8) };
    spawn(th, run_disjoint, args, T);
    join(th, T);
    size_t live = 0;
    for (int i = 0; i < T; i++)
        for (uint64_t slot = 0; slot < KEYS; slot++) {
            uint64_t key = slot * (uint64_t)T + (uint64_t)i;
            Value v;
            int found = ht_find(t, key, &v);
            CHECK(found == (args[i].ref[slot] != 0), "final presence of key %llu", (unsigned long long)key);
            if (found && args[i].ref[slot]) { CHECK(v.a == args[i].ref[slot] - 1, "final value of key %llu", (unsigned long long)key); }
            live += args[i].ref[slot] != 0;
        }
    CHECK(ht_size(t) == live, "final size %zu, reference %zu", ht_size(t), live);
    CHECK(ht_check(t) == 0, "invariants broken (%d)", ht_check(t));
    total_resizes += ht_resizes(t);
    for (int i = 0; i < T; i++) free(args[i].ref);
    ht_destroy(t);
}

static void test_shared(unsigned locks, unsigned flags, int T, uint64_t seed, int ops) {
    enum { KEYS = 128 };
    HTable *t = ht_create(1, locks, flags);
    pthread_t th[64];
    Arg args[64];
    for (int i = 0; i < T; i++) args[i] = (Arg){ .t = t, .id = i, .nthreads = T, .ops = ops, .seed = seed, .keys = KEYS, .net = xzalloc(KEYS * sizeof(int)) };
    spawn(th, run_shared, args, T);
    join(th, T);
    size_t live = 0;
    for (uint64_t key = 0; key < KEYS; key++) {
        int net = 0;
        for (int i = 0; i < T; i++) net += args[i].net[key];
        Value v;
        int found = ht_find(t, key, &v);
        CHECK(net == found, "key %llu: inserts - erases = %d, present = %d", (unsigned long long)key, net, found);
        live += (size_t)found;
    }
    CHECK(ht_size(t) == live, "final size %zu, present %zu", ht_size(t), live);
    CHECK(ht_check(t) == 0, "invariants broken");
    total_resizes += ht_resizes(t);
    for (int i = 0; i < T; i++) free(args[i].net);
    ht_destroy(t);
}

static void test_size_under_churn(unsigned locks, unsigned flags, int T, int ops) {
    HTable *t = ht_create(64, locks, flags);
    size_t base = 100;
    for (uint64_t k = 0; k < base; k++) ht_insert(t, k, make_value(k, 0));
    ht_thread_release();
    atomic_int stop = 0;
    pthread_t th[64], reader;
    Arg args[64], r = { .t = t, .nthreads = T, .stop = &stop, .base = base };
    for (int i = 0; i < T; i++) args[i] = (Arg){ .t = t, .id = i, .nthreads = T, .ops = ops / 4 };
    spawn(&reader, run_size_reader, &r, 1);
    spawn(th, run_churn, args, T);
    join(th, T);
    atomic_store(&stop, 1);
    join(&reader, 1);
    CHECK(ht_size(t) == base && ht_check(t) == 0, "after churn: size %zu", ht_size(t));
    ht_destroy(t);
}

static void test_growth(unsigned locks, unsigned flags, int T, uint64_t seed, int ops) {
    HTable *t = ht_create(1, locks, flags);
    atomic_int stop = 0;
    pthread_t th[64], reader;
    uint64_t each = (uint64_t)ops / 2;
    Arg args[64], r = { .t = t, .nthreads = T, .keys = each, .stop = &stop };
    for (int i = 0; i < T; i++) args[i] = (Arg){ .t = t, .id = i, .nthreads = T, .seed = seed, .keys = each };
    spawn(&reader, run_monotonic_reader, &r, 1);
    spawn(th, run_grow, args, T);
    join(th, T);
    atomic_store(&stop, 1);
    join(&reader, 1);
    CHECK(ht_size(t) == each * (size_t)T, "size after growth %zu, expected %zu", ht_size(t), (size_t)each * (size_t)T);
    CHECK(ht_check(t) == 0, "invariants broken after growth");
    CHECK(ht_resizes(t) > 0, "no resize happened");
    total_resizes += ht_resizes(t);
    ht_destroy(t);
}

static void test_fixed(unsigned locks) {
    HTable *t = ht_create(64, locks, HT_FIXED);
    size_t before = ht_buckets(t);
    for (uint64_t k = 0; k < 20000; k++) ht_insert(t, k, make_value(k, k));
    Value v;
    CHECK(ht_buckets(t) == before && ht_resizes(t) == 0, "fixed table resized");
    CHECK(ht_size(t) == 20000 && ht_find(t, 19999, &v) && ht_check(t) == 0, "fixed table contents");
    ht_destroy(t);
}

static void test_single_thread(unsigned locks, unsigned flags) {
    uint64_t ref[500] = {0};
    Arg a = { .t = ht_create(1, locks, flags), .id = 0, .nthreads = 1, .ops = 100000, .seed = 42, .keys = 500, .ref = ref };
    run_disjoint(&a);  // releases the node cache of this thread too
    size_t live = 0;
    for (int i = 0; i < 500; i++) live += ref[i] != 0;
    CHECK(ht_size(a.t) == live && ht_check(a.t) == 0, "single thread: size %zu reference %zu", ht_size(a.t), live);
    ht_destroy(a.t);
}

int main(int argc, char **argv) {
    int seeds = argc > 1 ? atoi(argv[1]) : 3, ops = argc > 2 ? atoi(argv[2]) : 20000;
    const unsigned lock_counts[] = { 1, 16, 1024 };
    const int threads[] = { 2, 8, 18 };
    const unsigned flag_sets[] = { 0, HT_PACKED | HT_MALLOC, HT_SHARED_SIZE };
    int runs = 0;
    for (int l = 0; l < 3; l++) {
        for (int f = 0; f < 3; f++) test_single_thread(lock_counts[l], flag_sets[f]);
        test_fixed(lock_counts[l]);
        for (int n = 0; n < 3; n++)
            for (int s = 0; s < seeds; s++) {
                unsigned flags = flag_sets[s % 3];
                test_disjoint(lock_counts[l], flags, threads[n], (uint64_t)s + 1, ops);
                test_shared(lock_counts[l], flags, threads[n], (uint64_t)s + 1, ops);
                // a shared atomic counter is not a snapshot of the table, so bounds on size()
                // are only checked for the per-stripe counts
                test_size_under_churn(lock_counts[l], flags & ~(unsigned)HT_SHARED_SIZE, threads[n], ops);
                test_growth(lock_counts[l], flags & ~(unsigned)HT_SHARED_SIZE, threads[n], (uint64_t)s + 1, ops);
                runs += 4;
            }
    }
    printf("%d multithreaded runs, %lu resizes during them, %ld checks, %ld failures\n", runs, total_resizes, atomic_load(&checks), atomic_load(&failures));
    if (!atomic_load(&failures)) printf("all tests passed\n");
    return atomic_load(&failures) != 0;
}
