// Shared helpers: clock, thread QoS, per-core-type cycle counters, allocation, RNG, arguments.
// The counter and QoS code is the same approach as Project A1 (src/platform.h).
#pragma once
#include <mach/mach_time.h>
#include <pthread.h>
#include <pthread/qos.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static inline uint64_t now_ns(void) {
    static mach_timebase_info_data_t tb;
    if (tb.denom == 0) mach_timebase_info(&tb);
    return mach_absolute_time() * tb.numer / tb.denom;
}

// A scheduling hint only. macOS offers no way to pin a thread to a core.
static inline void qos_interactive(void) { pthread_set_qos_class_self_np(QOS_CLASS_USER_INTERACTIVE, 0); }

// thread_selfcounts is a private, undocumented Darwin interface (XNU resource_private.h).
// Kind 4: instructions, cycles, user and system time per performance level (0 = Super).
typedef struct { uint64_t instructions, cycles, user_mach, system_mach; } LevelCount;
typedef struct { LevelCount level[2]; } Counts;
extern int thread_selfcounts(unsigned int kind, void *buf, size_t size);
static inline Counts read_counts(void) {
    Counts c;
    memset(&c, 0, sizeof c);
    if (thread_selfcounts(4, &c, sizeof c) != 0) memset(&c, 0, sizeof c);
    return c;
}

static inline void *xalloc(size_t bytes) {
    void *p = NULL;
    if (posix_memalign(&p, 16384, bytes ? bytes : 16384) != 0) { fprintf(stderr, "alloc of %zu bytes failed\n", bytes); exit(2); }
    return p;
}

typedef struct { uint64_t s; } Rng;
static inline uint64_t rng_next(Rng *r) {  // splitmix64
    uint64_t z = (r->s += 0x9E3779B97F4A7C15ULL);
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
    z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
    return z ^ (z >> 31);
}
static inline uint64_t rng_below(Rng *r, uint64_t n) { return (uint64_t)(((__uint128_t)rng_next(r) * n) >> 64); }
static inline double rng_unit(Rng *r) { return (double)(rng_next(r) >> 11) * 0x1.0p-53; }
// uniform in [0.5, 1.5): no zeros, no denormals
static inline float rng_value(Rng *r) { return (float)(0.5 + rng_unit(r)); }

static inline const char *arg_get(int argc, char **argv, const char *name, const char *def) {
    for (int i = 1; i + 1 < argc; i++) if (!strcmp(argv[i], name)) return argv[i + 1];
    return def;
}
static inline long arg_long(int argc, char **argv, const char *name, long def) {
    const char *v = arg_get(argc, argv, name, NULL);
    return v ? strtol(v, NULL, 10) : def;
}
