// Three approximate membership filters over 64-bit keys. Query paths are inline so that the
// benchmark loops contain no function calls; construction and updates are in filters.c.
#pragma once
#include "common.h"

static inline uint64_t hash64(uint64_t key, uint64_t seed) {  // MurmurHash3 finalizer
    uint64_t h = key + seed;
    h ^= h >> 33; h *= 0xff51afd7ed558ccdULL;
    h ^= h >> 33; h *= 0xc4ceb9fe1a85ec53ULL;
    return h ^ (h >> 33);
}
static inline uint32_t range32(uint32_t x, uint32_t n) { return (uint32_t)(((uint64_t)x * n) >> 32); }

// ============================ blocked Bloom filter ==========================================
// Every key sets and tests k bits inside one block of 256, 512 or 1024 bits.
#define BLOOM_MAX_K 24
extern const uint64_t bloom_salt[BLOOM_MAX_K];  // odd multipliers, one per probe
typedef struct {
    uint64_t *w;
    uint32_t nblocks;
    int log2bits, k;  // block of 1 << log2bits bits
    uint64_t seed;
    size_t bytes;
} Bloom;

static inline uint64_t *bloom_block(const Bloom *f, uint64_t h) {
    return f->w + (size_t)range32((uint32_t)(h >> 32), f->nblocks) * ((size_t)1 << (f->log2bits - 6));
}
// Returns on the first clear bit, so most negative lookups stop after a few probes.
static inline int bloom_contains(const Bloom *f, uint64_t key) {
    uint64_t h = hash64(key, f->seed), g = h * 0x9E3779B97F4A7C15ULL ^ (h >> 29);
    const uint64_t *b = bloom_block(f, h);
    for (int i = 0; i < f->k; i++) {
        uint32_t p = (uint32_t)((g * bloom_salt[i]) >> (64 - f->log2bits));
        if (!((b[p >> 6] >> (p & 63)) & 1)) return 0;
    }
    return 1;
}
// Same result without the early exit: always reads and combines all k bits.
static inline int bloom_contains_flat(const Bloom *f, uint64_t key) {
    uint64_t h = hash64(key, f->seed), g = h * 0x9E3779B97F4A7C15ULL ^ (h >> 29);
    const uint64_t *b = bloom_block(f, h);
    uint64_t all = 1;
    for (int i = 0; i < f->k; i++) {
        uint32_t p = (uint32_t)((g * bloom_salt[i]) >> (64 - f->log2bits));
        all &= b[p >> 6] >> (p & 63);
    }
    return (int)(all & 1);
}
static inline void bloom_insert(Bloom *f, uint64_t key) {
    uint64_t h = hash64(key, f->seed), g = h * 0x9E3779B97F4A7C15ULL ^ (h >> 29);
    uint64_t *b = bloom_block(f, h);
    for (int i = 0; i < f->k; i++) {
        uint32_t p = (uint32_t)((g * bloom_salt[i]) >> (64 - f->log2bits));
        b[p >> 6] |= 1ULL << (p & 63);
    }
}
void bloom_init(Bloom *f, size_t nkeys, double bits_per_key, int k, int block_bits, uint64_t seed);
void bloom_free(Bloom *f);

// ============================ packed fields =================================================
// Entry i of an array of w-bit fields (w <= 16). All widths use this one accessor.
static inline uint32_t packed_get(const uint8_t *t, size_t i, int w) {
    size_t bit = i * (size_t)w;
    uint32_t v;
    memcpy(&v, t + (bit >> 3), 4);
    return (v >> (bit & 7)) & ((1u << w) - 1);
}
static inline void packed_set(uint8_t *t, size_t i, int w, uint32_t x) {
    size_t bit = i * (size_t)w;
    uint32_t v, mask = ((1u << w) - 1) << (bit & 7);
    memcpy(&v, t + (bit >> 3), 4);
    v = (v & ~mask) | (x << (bit & 7));
    memcpy(t + (bit >> 3), &v, 4);
}

// ============================ XOR filter (static) ===========================================
typedef struct {
    uint8_t *t;
    uint32_t seg;  // slots = 3 * seg
    int w, built, attempts;
    uint64_t seed;
    size_t bytes;
} Xor;

static inline void xor_positions(const Xor *f, uint64_t h, uint32_t p[3]) {
    p[0] = range32((uint32_t)h, f->seg);
    p[1] = range32((uint32_t)((h << 21) | (h >> 43)), f->seg) + f->seg;
    p[2] = range32((uint32_t)((h << 42) | (h >> 22)), f->seg) + 2 * f->seg;
}
static inline uint32_t xor_fingerprint(const Xor *f, uint64_t h) { return (uint32_t)(h ^ (h >> 32)) & ((1u << f->w) - 1); }
static inline int xor_contains(const Xor *f, uint64_t key) {
    uint64_t h = hash64(key, f->seed);
    uint32_t p[3];
    xor_positions(f, h, p);
    return xor_fingerprint(f, h) == (packed_get(f->t, p[0], f->w) ^ packed_get(f->t, p[1], f->w) ^ packed_get(f->t, p[2], f->w));
}
// Builds over n distinct keys. Returns 0, or -1 if no seed in max_attempts could be peeled
// (which is what happens when the input holds duplicate keys). There is no insert or delete.
int xor_build(Xor *f, const uint64_t *keys, size_t n, int width, uint64_t seed, int max_attempts);
void xor_free(Xor *f);

// ============================ cuckoo filter =================================================
// Buckets of 4 fingerprints of f bits (4 <= f <= 16, packed), 0 = empty. The two candidate
// buckets of a fingerprint are i and (H(fp) - i) mod m, which works for any bucket count m.
#define CUCKOO_MAX_KICKS 500
typedef struct {
    uint8_t *t;
    uint32_t m;  // buckets
    int f;
    size_t count, bytes;
    uint64_t seed, lanes_lo, lanes_hi;
    Rng rng;
    // 1 reproduces a common bug: a failed insert drops the last evicted fingerprint
    int unsafe_drop;
} Cuckoo;

static inline uint64_t cuckoo_load_bucket(const Cuckoo *c, uint32_t i) {
    size_t bit = (size_t)i * 4 * (size_t)c->f;
    uint64_t v;
    memcpy(&v, c->t + (bit >> 3), 8);
    v >>= bit & 7;
    return c->f == 16 ? v : v & ((1ULL << (4 * c->f)) - 1);
}
// Nonzero if any of the four lanes equals fp (zero-lane test on bucket XOR fp).
static inline uint64_t cuckoo_match(const Cuckoo *c, uint64_t b, uint32_t fp) {
    uint64_t x = b ^ (c->lanes_lo * fp);
    return (x - c->lanes_lo) & ~x & c->lanes_hi;
}
static inline void cuckoo_hash(const Cuckoo *c, uint64_t key, uint32_t *i1, uint32_t *fp) {
    uint64_t h = hash64(key, c->seed);
    *i1 = range32((uint32_t)h, c->m);
    *fp = 1 + range32((uint32_t)(h >> 32), (1u << c->f) - 1);
}
static inline uint32_t cuckoo_alt(const Cuckoo *c, uint32_t i, uint32_t fp) {
    uint32_t hf = range32(fp * 0x9E3779B1u, c->m);
    return hf >= i ? hf - i : hf + (c->m - i);
}
// Returns after the first bucket if the fingerprint is there; a negative checks both.
static inline int cuckoo_contains(const Cuckoo *c, uint64_t key) {
    uint32_t i1, fp;
    cuckoo_hash(c, key, &i1, &fp);
    if (cuckoo_match(c, cuckoo_load_bucket(c, i1), fp)) return 1;
    return cuckoo_match(c, cuckoo_load_bucket(c, cuckoo_alt(c, i1, fp)), fp) != 0;
}
// Same result without the early return: always reads and tests both buckets.
static inline int cuckoo_contains_flat(const Cuckoo *c, uint64_t key) {
    uint32_t i1, fp;
    cuckoo_hash(c, key, &i1, &fp);
    uint64_t m = cuckoo_match(c, cuckoo_load_bucket(c, i1), fp)
               | cuckoo_match(c, cuckoo_load_bucket(c, cuckoo_alt(c, i1, fp)), fp);
    return m != 0;
}
void cuckoo_init(Cuckoo *c, size_t slots, int f, uint64_t seed);
void cuckoo_free(Cuckoo *c);
// Returns the number of evictions used, or -1 if the insert failed. A failed insert leaves
// the table exactly as it was (unless unsafe_drop is set).
int cuckoo_insert(Cuckoo *c, uint64_t key);
// Removes one copy of the key's fingerprint. Only call for keys that were inserted: deleting
// any other key can remove the fingerprint of a stored key. Returns 1 if something was removed.
int cuckoo_delete(Cuckoo *c, uint64_t key);
size_t cuckoo_occupied(const Cuckoo *c);  // counts nonzero slots (for invariant checks)
