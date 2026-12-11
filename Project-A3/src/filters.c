#include "filters.h"
#include <math.h>

const uint64_t bloom_salt[BLOOM_MAX_K] = {
    0x47b6137b44974d91ULL, 0x8824ad5ba2b7289dULL, 0x705495c72df1424bULL, 0x9efc49475c6bfb31ULL,
    0x5c4b2f9d8a1e6c37ULL, 0xd1b54a32d192ed03ULL, 0xaef17502108ef2d9ULL, 0x8cb92ba72f3d8dd7ULL,
    0xdb4f0b9175ae2165ULL, 0xbbe0563303a4615fULL, 0xa0761d6478bd642fULL, 0xe7037ed1a0b428dbULL,
    0x8ebc6af09c88c6e3ULL, 0x589965cc75374cc3ULL, 0x1d8e4e27c47d124fULL, 0xc2b2ae3d27d4eb4fULL,
    0x165667b19e3779f9ULL, 0x27d4eb2f165667c5ULL, 0x85ebca77c2b2ae63ULL, 0xff51afd7ed558ccdULL,
    0xc4ceb9fe1a85ec53ULL, 0x9fb21c651e98df25ULL, 0xd6e8feb86659fd93ULL, 0xa3aaacf1c2b3a8c5ULL };

void bloom_init(Bloom *f, size_t nkeys, double bits_per_key, int k, int block_bits, uint64_t seed) {
    memset(f, 0, sizeof *f);
    f->log2bits = __builtin_ctz((unsigned)block_bits);
    if (block_bits < 64 || (block_bits & (block_bits - 1)) || k < 1 || k > BLOOM_MAX_K) { fprintf(stderr, "bad Bloom parameters\n"); exit(2); }
    double bits = ceil(bits_per_key * (double)nkeys);
    f->nblocks = (uint32_t)ceil(bits / block_bits);
    if (f->nblocks == 0) f->nblocks = 1;
    f->k = k;
    f->seed = seed;
    f->bytes = (size_t)f->nblocks * (size_t)block_bits / 8;
    f->w = xzalloc(f->bytes);
}
void bloom_free(Bloom *f) { free(f->w); f->w = NULL; }

int xor_build(Xor *f, const uint64_t *keys, size_t n, int width, uint64_t seed, int max_attempts) {
    memset(f, 0, sizeof *f);
    if (width < 1 || width > 16) { fprintf(stderr, "bad XOR width\n"); exit(2); }
    f->w = width;
    f->seg = (uint32_t)((size_t)(1.23 * (double)n) + 32) / 3 + 1;
    size_t slots = 3 * (size_t)f->seg;
    f->bytes = (slots * (size_t)width + 7) / 8 + 4;
    f->t = xzalloc(f->bytes);
    // Peeling: for each slot, how many keys touch it and the XOR of their hashes.
    uint32_t *count = xalloc(slots * sizeof *count), *queue = xalloc(slots * sizeof *queue);
    uint64_t *mix = xalloc(slots * sizeof *mix);
    uint64_t *sh = xalloc(n * sizeof *sh);      // peeled hashes in order
    uint32_t *ss = xalloc(n * sizeof *ss);      // and the slot each one owns
    int ok = 0;
    Rng r = { seed };
    for (int a = 0; a < max_attempts && !ok; a++) {
        f->seed = rng_next(&r);
        f->attempts = a + 1;
        memset(count, 0, slots * sizeof *count);
        memset(mix, 0, slots * sizeof *mix);
        for (size_t i = 0; i < n; i++) {
            uint64_t h = hash64(keys[i], f->seed);
            uint32_t p[3];
            xor_positions(f, h, p);
            for (int j = 0; j < 3; j++) { count[p[j]]++; mix[p[j]] ^= h; }
        }
        size_t qn = 0, done = 0;
        for (size_t s = 0; s < slots; s++) if (count[s] == 1) queue[qn++] = (uint32_t)s;
        while (qn) {
            uint32_t s = queue[--qn];
            if (count[s] != 1) continue;
            uint64_t h = mix[s];
            sh[done] = h; ss[done] = s; done++;
            uint32_t p[3];
            xor_positions(f, h, p);
            for (int j = 0; j < 3; j++) {
                count[p[j]]--; mix[p[j]] ^= h;
                if (count[p[j]] == 1) queue[qn++] = p[j];
            }
        }
        ok = done == n;
    }
    if (ok) {  // assign in reverse peeling order; each owned slot is still zero
        for (size_t i = n; i-- > 0;) {
            uint64_t h = sh[i];
            uint32_t p[3], v = xor_fingerprint(f, h);
            xor_positions(f, h, p);
            for (int j = 0; j < 3; j++) if (p[j] != ss[i]) v ^= packed_get(f->t, p[j], width);
            packed_set(f->t, ss[i], width, v);
        }
        f->built = 1;
    }
    free(count); free(queue); free(mix); free(sh); free(ss);
    return ok ? 0 : -1;
}
void xor_free(Xor *f) { free(f->t); f->t = NULL; f->built = 0; }

void cuckoo_init(Cuckoo *c, size_t slots, int f, uint64_t seed) {
    memset(c, 0, sizeof *c);
    if (f < 4 || f > 16) { fprintf(stderr, "bad fingerprint width\n"); exit(2); }
    c->f = f;
    c->m = (uint32_t)((slots + 3) / 4);
    if (c->m == 0) c->m = 1;
    c->seed = seed;
    c->rng.s = seed ^ 0x5DEECE66DULL;
    for (int l = 0; l < 4; l++) c->lanes_lo |= 1ULL << (l * f);
    c->lanes_hi = c->lanes_lo << (f - 1);
    c->bytes = ((size_t)c->m * 4 * (size_t)f + 7) / 8 + 8;  // 8 bytes of padding for the 64-bit loads
    c->t = xzalloc(c->bytes);
}
void cuckoo_free(Cuckoo *c) { free(c->t); c->t = NULL; }

static inline uint32_t slot_get(const Cuckoo *c, uint64_t b, int s) { return (uint32_t)(b >> (s * c->f)) & ((1u << c->f) - 1); }
static inline void slot_set(Cuckoo *c, uint32_t i, int s, uint32_t fp) {
    size_t bit = (size_t)i * 4 * (size_t)c->f + (size_t)(s * c->f);
    uint32_t v, mask = ((1u << c->f) - 1) << (bit & 7);
    memcpy(&v, c->t + (bit >> 3), 4);
    v = (v & ~mask) | (fp << (bit & 7));
    memcpy(c->t + (bit >> 3), &v, 4);
}
static int bucket_put(Cuckoo *c, uint32_t i, uint32_t fp) {
    uint64_t b = cuckoo_load_bucket(c, i);
    for (int s = 0; s < 4; s++)
        if (slot_get(c, b, s) == 0) { slot_set(c, i, s, fp); return 1; }
    return 0;
}

int cuckoo_insert(Cuckoo *c, uint64_t key) {
    uint32_t i1, fp;
    cuckoo_hash(c, key, &i1, &fp);
    uint32_t i2 = cuckoo_alt(c, i1, fp);
    if (bucket_put(c, i1, fp) || bucket_put(c, i2, fp)) { c->count++; return 0; }
    uint32_t path[CUCKOO_MAX_KICKS];
    uint8_t slot[CUCKOO_MAX_KICKS];
    uint32_t i = (rng_next(&c->rng) & 1) ? i1 : i2;
    for (int k = 0; k < CUCKOO_MAX_KICKS; k++) {
        int s = (int)(rng_next(&c->rng) & 3);
        uint32_t victim = slot_get(c, cuckoo_load_bucket(c, i), s);
        slot_set(c, i, s, fp);
        path[k] = i; slot[k] = (uint8_t)s;
        fp = victim;
        i = cuckoo_alt(c, i, fp);
        if (bucket_put(c, i, fp)) { c->count++; return k + 1; }
    }
    if (c->unsafe_drop) return -1;  // the new key stays in; fp, some older key's, is lost
    // Undo the evictions newest first, so that no stored fingerprint is lost.
    for (int k = CUCKOO_MAX_KICKS; k-- > 0;) {
        uint32_t placed = slot_get(c, cuckoo_load_bucket(c, path[k]), slot[k]);
        slot_set(c, path[k], slot[k], fp);
        fp = placed;
    }
    return -1;
}

int cuckoo_delete(Cuckoo *c, uint64_t key) {
    uint32_t i, fp;
    cuckoo_hash(c, key, &i, &fp);
    for (int side = 0; side < 2; side++) {
        uint64_t b = cuckoo_load_bucket(c, i);
        for (int s = 0; s < 4; s++)
            if (slot_get(c, b, s) == fp) { slot_set(c, i, s, 0); c->count--; return 1; }
        i = cuckoo_alt(c, i, fp);
    }
    return 0;
}

size_t cuckoo_occupied(const Cuckoo *c) {
    size_t n = 0;
    for (uint32_t i = 0; i < c->m; i++) {
        uint64_t b = cuckoo_load_bucket(c, i);
        for (int s = 0; s < 4; s++) n += slot_get(c, b, s) != 0;
    }
    return n;
}
