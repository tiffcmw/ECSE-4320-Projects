// One benchmark configuration per process; prints one CSV row.
//   bench --header
//   bench exp=tput|lat|contend|insert|fs wl=lookup|update|mixed locks=N [nolock=1] [packed=1]
//         [shared=1] [grow=1] [malloc=1] n=KEYS threads=T [buckets=B] [dur=ms] [warm=ms] [rep=R] [spacing=B] [kind=rmw|plain]
// Tables have a fixed capacity (n buckets unless given) except with grow=1.
// Threads are created and parked before any timed region starts.
#include "common.h"
#include "htable.h"
#include <notify.h>
#include <stdatomic.h>
#include <sys/resource.h>
#include <unistd.h>

#define MAX_T 64
#define CACHE_PRIME 1024    // nodes each thread holds before a steady workload starts
#define LAT_CAP (1u << 20)  // latency samples kept per thread
#define LAT_EVERY 8         // every 8th operation is timed in exp=lat
#define CHUNK 64
#define INSERT_TOTAL (1u << 21)  // exp=insert fills the table until this many keys were inserted

enum { WARM, MEASURE, STOP };

typedef struct {
    char exp[8], wl[8], kind[8];
    unsigned locks;
    int nolock, packed, shared, grow, use_malloc, threads, dur, warm, rep, spacing;
    size_t n, buckets;  // buckets = 0 means n
} Cfg;
static Cfg cfg = { .exp = "tput", .wl = "mixed", .kind = "rmw", .locks = 1024, .threads = 1, .dur = 200, .warm = 50, .spacing = 128, .n = 16384 };

typedef struct {
    _Alignas(LINE) int id;
    uint64_t ops, t_start, t_end, acquired, contended, sink, super_cycles, cycles, instructions, user, system;
    uint32_t *lat;
    uint64_t nlat;
} Worker;
static Worker workers[MAX_T];

static HTable *table;
static _Alignas(LINE) atomic_int phase;
static _Alignas(LINE) atomic_int ready, done, arrived;
static _Alignas(LINE) atomic_uint prepare, generation;
static _Alignas(LINE) atomic_size_t next_key;
static char *counters;

static unsigned read_pct, insert_pct;  // the rest of 100 is erase

static inline void one_op(Rng *r, uint64_t *sink) {
    uint64_t x = rng_next(r);
    uint64_t id = (uint64_t)(((__uint128_t)x * (2 * cfg.n)) >> 64);  // uniform over 2N keys, N present
    unsigned kind = (unsigned)((x & 0xffffff) % 100);
    if (kind < read_pct) {
        Value v;
        if (ht_find(table, id, &v)) *sink += v.a;
    } else if (kind < read_pct + insert_pct) {
        *sink += (uint64_t)ht_insert(table, id, (Value){ id, ~id });
    } else {
        *sink += (uint64_t)ht_erase(table, id);
    }
}

static void add_counts(Worker *w, Counts a, Counts b) {
    for (int l = 0; l < 2; l++) {
        w->cycles += b.level[l].cycles - a.level[l].cycles;
        w->instructions += b.level[l].instructions - a.level[l].instructions;
        w->user += b.level[l].user_mach - a.level[l].user_mach;
        w->system += b.level[l].system_mach - a.level[l].system_mach;
    }
    w->super_cycles += b.level[0].cycles - a.level[0].cycles;
}

// exp=tput, lat, contend: run operations until told to stop; count only the MEASURE phase.
static void *run_mix(void *p) {
    Worker *w = p;
    qos_interactive();
    Rng r = { mix64((uint64_t)cfg.rep * 1009 + (uint64_t)w->id + 1) };  // same stream for every strategy
    int latency = !strcmp(cfg.exp, "lat"), started = 0;
    uint64_t ops = 0, nlat = 0, a0 = 0, c0 = 0;
    Counts before = {0};
    if (!cfg.use_malloc) ht_thread_reserve(CACHE_PRIME);
    atomic_fetch_add(&ready, 1);
    for (;;) {
        int ph = atomic_load_explicit(&phase, memory_order_acquire);
        if (ph == STOP) break;
        if (ph == MEASURE && !started) {
            started = 1;
            ops = 0;
            nlat = 0;
            ht_lock_counts(&a0, &c0);
            before = read_counts();
            w->t_start = mach_absolute_time();
        }
        if (latency) {
            for (int i = 0; i < CHUNK; i++) {
                if (i % LAT_EVERY == 0) {
                    uint64_t t0 = mach_absolute_time();
                    one_op(&r, &w->sink);
                    uint64_t t1 = mach_absolute_time();
                    w->lat[nlat++ & (LAT_CAP - 1)] = (uint32_t)(t1 - t0);
                } else {
                    one_op(&r, &w->sink);
                }
            }
        } else {
            for (int i = 0; i < CHUNK; i++) one_op(&r, &w->sink);
        }
        ops += CHUNK;
    }
    w->t_end = mach_absolute_time();
    add_counts(w, before, read_counts());
    uint64_t a1, c1;
    ht_lock_counts(&a1, &c1);
    w->acquired = a1 - a0;
    w->contended = c1 - c0;
    w->ops = ops;
    w->nlat = nlat < LAT_CAP ? nlat : LAT_CAP;
    ht_thread_release();
    return NULL;
}

// exp=insert: every round, the threads share out N distinct keys in chunks.
static void *run_insert(void *p) {
    Worker *w = p;
    qos_interactive();
    unsigned rounds = INSERT_TOTAL / (unsigned)cfg.n;
    atomic_fetch_add(&ready, 1);
    for (unsigned round = 1; round <= rounds; round++) {
        // Sleep while the main thread builds the next table. Only the T workers spin at the
        // release: with the main thread spinning too, 19 runnable threads would share 18 cores.
        while (atomic_load_explicit(&prepare, memory_order_acquire) != round) usleep(50);
        // untimed: refill the node cache with this thread's share, with some slack for fast cores
        if (!cfg.use_malloc) ht_thread_reserve(cfg.n * 3 / 2 / (size_t)cfg.threads + CHUNK);
        atomic_fetch_add_explicit(&arrived, 1, memory_order_release);
        while (atomic_load_explicit(&generation, memory_order_acquire) != round) {}
        Counts before = read_counts();
        for (;;) {
            size_t first = atomic_fetch_add_explicit(&next_key, CHUNK, memory_order_relaxed);
            if (first >= cfg.n) break;
            size_t end = first + CHUNK < cfg.n ? first + CHUNK : cfg.n;
            for (size_t i = first; i < end; i++) w->sink += (uint64_t)ht_insert(table, 2 * i, (Value){ 2 * i, ~(2 * i) });
            w->ops += end - first;
        }
        w->t_end = mach_absolute_time();
        add_counts(w, before, read_counts());
        atomic_fetch_add_explicit(&done, 1, memory_order_release);
    }
    ht_thread_release();
    return NULL;
}

// exp=fs: each thread increments only its own counter; only the spacing between counters varies.
static void *run_fs(void *p) {
    Worker *w = p;
    qos_interactive();
    _Atomic uint64_t *c = (_Atomic uint64_t *)(counters + (size_t)w->id * (size_t)cfg.spacing);
    int rmw = !strcmp(cfg.kind, "rmw"), started = 0;
    uint64_t ops = 0;
    Counts before = {0};
    atomic_fetch_add(&ready, 1);
    for (;;) {
        int ph = atomic_load_explicit(&phase, memory_order_acquire);
        if (ph == STOP) break;
        if (ph == MEASURE && !started) {
            started = 1;
            ops = 0;
            before = read_counts();
            w->t_start = mach_absolute_time();
        }
        if (rmw)
            for (int i = 0; i < 1024; i++) atomic_fetch_add_explicit(c, 1, memory_order_relaxed);
        else
            for (int i = 0; i < 1024; i++)
                atomic_store_explicit(c, atomic_load_explicit(c, memory_order_relaxed) + 1, memory_order_relaxed);
        ops += 1024;
    }
    w->t_end = mach_absolute_time();
    add_counts(w, before, read_counts());
    w->ops = ops;
    return NULL;
}

static int cmp_u32(const void *a, const void *b) {
    uint32_t x = *(const uint32_t *)a, y = *(const uint32_t *)b;
    return (x > y) - (x < y);
}

static void parse(const char *s) {
    char key[16];
    const char *eq = strchr(s, '=');
    if (!eq || (size_t)(eq - s) >= sizeof key) { fprintf(stderr, "bad argument %s\n", s); exit(2); }
    memcpy(key, s, (size_t)(eq - s));
    key[eq - s] = 0;
    const char *v = eq + 1;
    if (!strcmp(key, "exp")) snprintf(cfg.exp, sizeof cfg.exp, "%s", v);
    else if (!strcmp(key, "wl")) snprintf(cfg.wl, sizeof cfg.wl, "%s", v);
    else if (!strcmp(key, "kind")) snprintf(cfg.kind, sizeof cfg.kind, "%s", v);
    else if (!strcmp(key, "locks")) cfg.locks = (unsigned)atol(v);
    else if (!strcmp(key, "nolock")) cfg.nolock = atoi(v);
    else if (!strcmp(key, "packed")) cfg.packed = atoi(v);
    else if (!strcmp(key, "shared")) cfg.shared = atoi(v);
    else if (!strcmp(key, "grow")) cfg.grow = atoi(v);
    else if (!strcmp(key, "malloc")) cfg.use_malloc = atoi(v);
    else if (!strcmp(key, "threads")) cfg.threads = atoi(v);
    else if (!strcmp(key, "dur")) cfg.dur = atoi(v);
    else if (!strcmp(key, "warm")) cfg.warm = atoi(v);
    else if (!strcmp(key, "rep")) cfg.rep = atoi(v);
    else if (!strcmp(key, "spacing")) cfg.spacing = atoi(v);
    else if (!strcmp(key, "n")) cfg.n = (size_t)atoll(v);
    else if (!strcmp(key, "buckets")) cfg.buckets = (size_t)atoll(v);
    else { fprintf(stderr, "unknown key %s\n", key); exit(2); }
}

#define HEADER "exp,wl,locks,nolock,packed,shared,grow,malloc,n,threads,spacing,kind,rep,ops,secs,mops,cycles_per_op,instr_per_op," \
    "super_share,sys_share,csw_per_kop,contended_share,lat_p50,lat_p95,lat_p99,lat_p999,timer_p50," \
    "buckets,resizes,stripe_bytes,check,thermal,thread_super,thread_ops"

int main(int argc, char **argv) {
    if (argc == 2 && !strcmp(argv[1], "--header")) { puts(HEADER); return 0; }
    for (int i = 1; i < argc; i++) parse(argv[i]);
    if (cfg.threads < 1 || cfg.threads > MAX_T) { fprintf(stderr, "bad thread count\n"); return 2; }
    if (!strcmp(cfg.wl, "lookup")) { read_pct = 100; insert_pct = 0; }
    else if (!strcmp(cfg.wl, "update")) { read_pct = 0; insert_pct = 50; }
    else if (!strcmp(cfg.wl, "mixed")) { read_pct = 70; insert_pct = 15; }
    else if (strcmp(cfg.wl, "insert") && strcmp(cfg.wl, "none")) { fprintf(stderr, "bad workload\n"); return 2; }
    int is_insert = !strcmp(cfg.exp, "insert"), is_fs = !strcmp(cfg.exp, "fs");
    if (cfg.nolock && (is_insert || is_fs || read_pct != 100)) { fprintf(stderr, "nolock is only safe for lookup\n"); return 2; }
    if (!cfg.buckets) cfg.buckets = cfg.n;
    qos_interactive();
    int token = 0;
    notify_register_check("com.apple.system.thermalpressurelevel", &token);
    unsigned flags = (cfg.packed ? HT_PACKED : 0) | (cfg.shared ? HT_SHARED_SIZE : 0) |
                     (!strcmp(cfg.exp, "contend") ? HT_COUNT_LOCKS : 0) | (cfg.grow ? 0 : HT_FIXED) |
                     (cfg.use_malloc ? HT_MALLOC : 0);
    size_t stripe_bytes = 0;
    if (!is_insert && !is_fs) {
        table = ht_create(cfg.buckets, cfg.locks, flags);
        for (size_t i = 0; i < cfg.n; i++) ht_insert(table, 2 * i, (Value){ 2 * i, ~(2 * i) });
        if (cfg.nolock) {  // same contents, no locking
            HTable *u = ht_create(cfg.buckets, cfg.locks, flags | HT_NOLOCK);
            for (size_t i = 0; i < cfg.n; i++) ht_insert(u, 2 * i, (Value){ 2 * i, ~(2 * i) });
            ht_destroy(table);
            table = u;
        }
        stripe_bytes = ht_stripe_bytes(table);
    }
    if (is_fs) counters = xzalloc((size_t)MAX_T * 256);

    pthread_t th[MAX_T];
    for (int i = 0; i < cfg.threads; i++) {
        workers[i].id = i;
        if (!strcmp(cfg.exp, "lat")) workers[i].lat = xzalloc(LAT_CAP * sizeof(uint32_t));
        if (pthread_create(&th[i], NULL, is_insert ? run_insert : is_fs ? run_fs : run_mix, &workers[i]) != 0) { fprintf(stderr, "thread create failed\n"); return 2; }
    }
    while (atomic_load(&ready) < cfg.threads) usleep(100);

    struct rusage r0, r1;
    double secs = 0;
    size_t buckets = 0;
    unsigned resizes = 0;
    int check = 0;
    if (is_insert) {
        unsigned rounds = INSERT_TOTAL / (unsigned)cfg.n;
        getrusage(RUSAGE_SELF, &r0);
        for (unsigned round = 1; round <= rounds; round++) {
            table = ht_create(cfg.grow ? 4096 : cfg.buckets, cfg.locks, flags);
            atomic_store(&next_key, 0);
            atomic_store(&done, 0);
            atomic_store_explicit(&prepare, round, memory_order_release);
            while (atomic_load_explicit(&arrived, memory_order_acquire) < (int)(round * (unsigned)cfg.threads)) usleep(50);
            uint64_t t0 = mach_absolute_time();
            atomic_store_explicit(&generation, round, memory_order_release);
            while (atomic_load_explicit(&done, memory_order_acquire) < cfg.threads) usleep(100);
            uint64_t t1 = 0;
            for (int i = 0; i < cfg.threads; i++) if (workers[i].t_end > t1) t1 = workers[i].t_end;
            secs += (double)(t1 - t0) * tick_ns() * 1e-9;
            if (ht_size(table) != cfg.n) check |= 16;
            if (round == 1) check |= ht_check(table);
            buckets = ht_buckets(table);
            resizes = ht_resizes(table);
            stripe_bytes = ht_stripe_bytes(table);
            ht_destroy(table);
        }
        getrusage(RUSAGE_SELF, &r1);  // includes the untimed table setup between rounds
        for (int i = 0; i < cfg.threads; i++) pthread_join(th[i], NULL);
    } else {
        usleep((useconds_t)cfg.warm * 1000);
        getrusage(RUSAGE_SELF, &r0);
        atomic_store_explicit(&phase, MEASURE, memory_order_release);
        usleep((useconds_t)cfg.dur * 1000);
        atomic_store_explicit(&phase, STOP, memory_order_release);
        getrusage(RUSAGE_SELF, &r1);
        for (int i = 0; i < cfg.threads; i++) pthread_join(th[i], NULL);
        uint64_t first = UINT64_MAX, last = 0;
        for (int i = 0; i < cfg.threads; i++) {
            if (!workers[i].t_start) { fprintf(stderr, "a thread never started measuring\n"); return 3; }
            if (workers[i].t_start < first) first = workers[i].t_start;
            if (workers[i].t_end > last) last = workers[i].t_end;
        }
        secs = (double)(last - first) * tick_ns() * 1e-9;
        if (!is_fs) {
            check = ht_check(table);
            buckets = ht_buckets(table);
            resizes = ht_resizes(table);
        }
    }

    uint64_t ops = 0, cycles = 0, instr = 0, super = 0, user = 0, sys = 0, acq = 0, con = 0, nlat = 0;
    for (int i = 0; i < cfg.threads; i++) {
        Worker *w = &workers[i];
        ops += w->ops; cycles += w->cycles; instr += w->instructions; super += w->super_cycles;
        user += w->user; sys += w->system; acq += w->acquired; con += w->contended; nlat += w->nlat;
    }
    double p[4] = {0}, timer = 0;
    if (nlat) {
        uint32_t *all = xalloc(nlat * sizeof *all);
        size_t k = 0;
        for (int i = 0; i < cfg.threads; i++) { memcpy(all + k, workers[i].lat, workers[i].nlat * sizeof *all); k += workers[i].nlat; }
        qsort(all, k, sizeof *all, cmp_u32);
        const double q[4] = { 0.5, 0.95, 0.99, 0.999 };
        for (int i = 0; i < 4; i++) p[i] = all[(size_t)(q[i] * (double)(k - 1))] * tick_ns();
        enum { M = 100001 };  // cost of the two clock reads alone
        static uint32_t empty[M];
        for (int i = 0; i < M; i++) { uint64_t a = mach_absolute_time(), b = mach_absolute_time(); empty[i] = (uint32_t)(b - a); }
        qsort(empty, M, sizeof *empty, cmp_u32);
        timer = empty[M / 2] * tick_ns();
    }
    uint64_t thermal = 0;
    notify_get_state(token, &thermal);
    double d = ops ? (double)ops : 1;
    printf("%s,%s,%u,%d,%d,%d,%d,%d,%zu,%d,%d,%s,%d,%llu,%.6f,%.4f,%.2f,%.2f,%.4f,%.4f,%.4f,%.6f,%.1f,%.1f,%.1f,%.1f,%.1f,%zu,%u,%zu,%d,%llu,",
           cfg.exp, is_fs ? "none" : is_insert ? "insert" : cfg.wl, is_fs ? 0 : cfg.locks, cfg.nolock, cfg.packed, cfg.shared, cfg.grow, cfg.use_malloc,
           is_fs ? 0 : cfg.n, cfg.threads, is_fs ? cfg.spacing : 0, is_fs ? cfg.kind : "none", cfg.rep,
           (unsigned long long)ops, secs, (double)ops / secs / 1e6, (double)cycles / d, (double)instr / d,
           cycles ? (double)super / (double)cycles : 0, user + sys ? (double)sys / (double)(user + sys) : 0,
           // macOS does not split voluntary from involuntary switches reliably: report the sum
           1000.0 * (double)(r1.ru_nvcsw + r1.ru_nivcsw - r0.ru_nvcsw - r0.ru_nivcsw) / d,
           acq ? (double)con / (double)acq : 0, p[0], p[1], p[2], p[3], timer, buckets, resizes, stripe_bytes, check,
           (unsigned long long)thermal);
    for (int i = 0; i < cfg.threads; i++) printf("%s%.2f", i ? ";" : "", workers[i].cycles ? (double)workers[i].super_cycles / (double)workers[i].cycles : 0);
    putchar(',');
    for (int i = 0; i < cfg.threads; i++) printf("%s%llu", i ? ";" : "", (unsigned long long)workers[i].ops);
    putchar('\n');
    return check ? 1 : 0;
}
