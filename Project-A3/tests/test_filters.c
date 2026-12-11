// Correctness tests: no false negatives (also after deletes and failed inserts), randomized
// differential test against an exact reference, packing invariants and FPR sanity bounds.
#include "filters.h"
#include <math.h>

static long checks, failures;
#define CHECK(cond, ...) do { checks++; if (!(cond)) { failures++; if (failures < 20) { printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } } while (0)

static uint64_t *make_keys(size_t n, uint64_t base) {
    uint64_t *k = xalloc(n * 8);
    for (size_t i = 0; i < n; i++) k[i] = key_of(base + i);
    return k;
}

static void test_packing(void) {
    for (int w = 1; w <= 16; w++) {
        enum { N = 257 };
        uint8_t *t = xzalloc(N * 2 + 8);
        uint32_t ref[N] = {0};
        Rng r = { (uint64_t)w };
        for (int it = 0; it < 4000; it++) {
            int i = (int)rng_below(&r, N);
            ref[i] = (uint32_t)rng_next(&r) & ((1u << w) - 1);
            packed_set(t, i, w, ref[i]);
        }
        for (int i = 0; i < N; i++) CHECK(packed_get(t, i, w) == ref[i], "packed w=%d i=%d", w, i);
        free(t);
    }
    // bucket match: exact for "some lane equals fp", for every width
    for (int f = 4; f <= 16; f++) {
        Cuckoo c;
        cuckoo_init(&c, 64, f, 1);
        Rng r = { (uint64_t)f * 77 };
        for (int it = 0; it < 20000; it++) {
            uint64_t b = 0;
            uint32_t lane[4], fp = 1 + (uint32_t)rng_below(&r, (1u << f) - 1);
            int want = 0;
            for (int l = 0; l < 4; l++) {
                // mostly values near fp, where the borrow of the zero-lane test could go wrong
                lane[l] = rng_below(&r, 2) ? (uint32_t)rng_next(&r) & ((1u << f) - 1) : (fp + (uint32_t)rng_below(&r, 3) - 1) & ((1u << f) - 1);
                b |= (uint64_t)lane[l] << (l * f);
                want |= lane[l] == fp;
            }
            CHECK((cuckoo_match(&c, b, fp) != 0) == want, "match f=%d b=%llx fp=%u", f, (unsigned long long)b, fp);
        }
        cuckoo_free(&c);
    }
}

static void test_bloom(size_t n, double bpk, int k, int block) {
    uint64_t *keys = make_keys(n, 0);
    Bloom f;
    bloom_init(&f, n, bpk, k, block, 11);
    CHECK(!bloom_contains(&f, keys[0]), "empty Bloom reports a key");
    for (size_t i = 0; i < n; i++) bloom_insert(&f, keys[i]);
    size_t fn = 0;
    for (size_t i = 0; i < n; i++) fn += !bloom_contains(&f, keys[i]);
    CHECK(fn == 0, "Bloom false negatives %zu (n=%zu block=%d)", fn, n, block);
    size_t differ = 0;  // the branch-free query must agree on stored and unstored keys
    for (size_t i = 0; i < 100000; i++) {
        uint64_t key = key_of(i & 1 ? NEG_BASE + i : i % n);
        differ += bloom_contains(&f, key) != bloom_contains_flat(&f, key);
    }
    CHECK(differ == 0, "branch-free Bloom differs on %zu keys", differ);
    free(keys);
    bloom_free(&f);
}

static void test_xor(size_t n, int w) {
    uint64_t *keys = make_keys(n, 0);
    Xor f;
    CHECK(xor_build(&f, keys, n, w, 3, 100) == 0, "xor build n=%zu w=%d", n, w);
    size_t fn = 0, fp = 0, neg = 200000;
    for (size_t i = 0; i < n; i++) fn += !xor_contains(&f, keys[i]);
    CHECK(fn == 0, "XOR false negatives %zu (n=%zu w=%d)", fn, n, w);
    if (n >= 1000) {
        for (size_t i = 0; i < neg; i++) fp += xor_contains(&f, key_of(NEG_BASE + i));
        double p = ldexp(1.0, -w), mean = p * (double)neg;
        CHECK(fabs((double)fp - mean) < 6 * sqrt(mean) + 3, "XOR FPR w=%d: %zu vs %.1f", w, fp, mean);
    }
    xor_free(&f);
    free(keys);
}

static void test_xor_duplicates(void) {
    uint64_t *keys = make_keys(1000, 0);
    keys[999] = keys[0];
    Xor f;
    CHECK(xor_build(&f, keys, 1000, 8, 3, 20) == -1 && !f.built, "XOR build with a duplicate key must fail");
    xor_free(&f);
    free(keys);
}

// Fill, delete half, reinsert, delete all.
static void test_cuckoo_basic(size_t slots, int f) {
    size_t n = slots * 85 / 100;
    uint64_t *keys = make_keys(n, 0);
    Cuckoo c;
    cuckoo_init(&c, slots, f, 5);
    size_t fails = 0;
    char *in = xzalloc(n);
    for (size_t i = 0; i < n; i++) { in[i] = cuckoo_insert(&c, keys[i]) >= 0; fails += !in[i]; }
    for (size_t i = 0; i < n; i++) CHECK(!in[i] || cuckoo_contains(&c, keys[i]), "cuckoo false negative f=%d i=%zu", f, i);
    size_t differ = 0;
    for (size_t i = 0; i < 20000; i++) {
        uint64_t key = i & 1 ? key_of(NEG_BASE + i) : keys[i % n];
        differ += cuckoo_contains(&c, key) != cuckoo_contains_flat(&c, key);
    }
    CHECK(differ == 0, "branch-free cuckoo differs on %zu keys", differ);
    CHECK(c.count == n - fails && cuckoo_occupied(&c) == c.count, "count %zu occupied %zu f=%d", c.count, cuckoo_occupied(&c), f);
    for (size_t i = 0; i < n; i += 2) if (in[i]) { CHECK(cuckoo_delete(&c, keys[i]), "delete of inserted key f=%d", f); in[i] = 0; }
    for (size_t i = 0; i < n; i++) CHECK(!in[i] || cuckoo_contains(&c, keys[i]), "false negative after delete f=%d i=%zu", f, i);
    CHECK(cuckoo_occupied(&c) == c.count, "occupied after delete");
    for (size_t i = 0; i < n; i += 2) in[i] = cuckoo_insert(&c, keys[i]) >= 0;
    for (size_t i = 0; i < n; i++) CHECK(!in[i] || cuckoo_contains(&c, keys[i]), "false negative after reinsert f=%d", f);
    for (size_t i = 0; i < n; i++) if (in[i]) CHECK(cuckoo_delete(&c, keys[i]), "final delete f=%d", f);
    CHECK(c.count == 0 && cuckoo_occupied(&c) == 0, "table not empty after deleting everything: %zu", c.count);
    free(in);
    free(keys);
    cuckoo_free(&c);
}

// Drive the filter into failure repeatedly: a failed insert must change nothing.
static void test_cuckoo_full(size_t slots, int f) {
    Cuckoo c;
    cuckoo_init(&c, slots, f, 9);
    uint64_t *stored = xalloc((slots + 8) * 8);
    uint8_t *before = xalloc(c.bytes);
    size_t ns = 0, fails = 0;
    for (uint64_t id = 0; fails < 200 && id < 4 * slots + 1000; id++) {
        uint64_t key = key_of(id);
        memcpy(before, c.t, c.bytes);
        size_t count = c.count;
        if (cuckoo_insert(&c, key) >= 0) stored[ns++] = key;
        else {
            fails++;
            CHECK(memcmp(before, c.t, c.bytes) == 0 && c.count == count, "failed insert changed the table f=%d slots=%zu", f, slots);
        }
    }
    CHECK(fails > 0, "the table never filled (slots=%zu)", slots);
    for (size_t i = 0; i < ns; i++) CHECK(cuckoo_contains(&c, stored[i]), "false negative after failures f=%d", f);
    CHECK(cuckoo_occupied(&c) == ns, "occupied %zu stored %zu", cuckoo_occupied(&c), ns);
    free(stored);
    free(before);
    cuckoo_free(&c);
}

// The known-bad variant must be caught by the same kind of check (shows the test has teeth).
static void test_unsafe_drop_is_detected(void) {
    Cuckoo c;
    cuckoo_init(&c, 4096, 16, 9);
    c.unsafe_drop = 1;
    uint64_t stored[5000];
    size_t ns = 0, fails = 0, fn = 0;
    for (uint64_t id = 0; fails < 20 && ns < 4999; id++) {
        if (cuckoo_insert(&c, key_of(id)) >= 0) stored[ns++] = key_of(id);
        else fails++;
    }
    for (size_t i = 0; i < ns; i++) fn += !cuckoo_contains(&c, stored[i]);
    CHECK(fn > 0, "dropping the victim should create false negatives");
    cuckoo_free(&c);
}

// Random inserts, deletes (of present keys only) and queries against an exact reference.
static void test_cuckoo_random(size_t slots, int f, uint64_t seed) {
    Cuckoo c;
    cuckoo_init(&c, slots, f, seed);
    size_t universe = slots * 2, nlive = 0;
    uint32_t *where = xzalloc(universe * 4), *live = xalloc(universe * 4);  // where[id] = index in live + 1
    Rng r = { seed * 31 };
    for (int op = 0; op < 200000; op++) {
        uint64_t kind = rng_below(&r, 10);
        if (kind < 5) {
            uint32_t id = (uint32_t)rng_below(&r, universe);
            if (!where[id] && cuckoo_insert(&c, key_of(id)) >= 0) { live[nlive] = id; where[id] = (uint32_t)++nlive; }
        } else if (kind < 8 && nlive) {
            size_t j = rng_below(&r, nlive);
            uint32_t id = live[j];
            CHECK(cuckoo_delete(&c, key_of(id)), "delete of live key failed");
            where[id] = 0;
            live[j] = live[--nlive];
            if (j < nlive) where[live[j]] = (uint32_t)j + 1;
        } else if (nlive) {
            uint32_t id = live[rng_below(&r, nlive)];
            CHECK(cuckoo_contains(&c, key_of(id)), "false negative in random test f=%d op=%d", f, op);
        }
    }
    for (size_t j = 0; j < nlive; j++) CHECK(cuckoo_contains(&c, key_of(live[j])), "false negative at end");
    CHECK(c.count == nlive && cuckoo_occupied(&c) == nlive, "count %zu reference %zu", c.count, nlive);
    free(where);
    free(live);
    cuckoo_free(&c);
}

static void test_cuckoo_fpr(int f) {
    size_t slots = 1 << 18, n = slots * 90 / 100, neg = 1000000, fp = 0;
    Cuckoo c;
    cuckoo_init(&c, slots, f, 21);
    for (size_t i = 0; i < n; i++) cuckoo_insert(&c, key_of(i));
    for (size_t i = 0; i < neg; i++) fp += cuckoo_contains(&c, key_of(NEG_BASE + i));
    double model = 1 - pow(1 - 1.0 / ((1 << f) - 1), 8 * (double)c.count / (4.0 * c.m));
    CHECK(fabs((double)fp / (double)neg / model - 1) < 0.15 + 6 / sqrt(model * (double)neg), "cuckoo FPR f=%d: %g vs %g", f, (double)fp / neg, model);
    cuckoo_free(&c);
}

int main(void) {
    test_packing();
    size_t sizes[] = { 1, 2, 3, 100, 1000, 100000 };
    for (int s = 0; s < 6; s++) {
        for (int b = 256; b <= 1024; b *= 2) test_bloom(sizes[s], 10, 7, b);
        for (int w = 4; w <= 16; w++) test_xor(sizes[s], w);
    }
    test_xor_duplicates();
    size_t slots[] = { 8, 64, 1000, 65536 };
    for (int s = 0; s < 4; s++)
        for (int f = 6; f <= 16; f++) { test_cuckoo_basic(slots[s], f); test_cuckoo_full(slots[s], f); }
    for (int f = 8; f <= 16; f++) test_cuckoo_random(4096, f, (uint64_t)f);
    test_unsafe_drop_is_detected();
    for (int f = 8; f <= 16; f += 2) test_cuckoo_fpr(f);
    printf("%ld checks, %ld failures\n", checks, failures);
    if (!failures) printf("all tests passed\n");
    return failures != 0;
}
