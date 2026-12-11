// Pointer-chase latency benchmark (Mechanism 1, interaction E3a).
// One invocation = one configuration; prints one CSV row per repetition.
// Args: --bytes N --stride S --mode random|seq|paged_rand --reps R --warmups W --steps K
//       --qos interactive|initiated|default|utility|background|none --header
#include "chase_core.h"

int main(int argc, char **argv) {
    size_t bytes = (size_t)arg_long(argc, argv, "--bytes", 1 << 20);
    size_t stride = (size_t)arg_long(argc, argv, "--stride", 128);
    const char *mode_s = arg_get(argc, argv, "--mode", "random");
    ChaseMode mode = strcmp(mode_s, "seq") == 0 ? CHASE_SEQ : CHASE_RANDOM;
    int paged = strcmp(mode_s, "paged_rand") == 0;  // one node per 16 KB page; --stride is ignored
    int reps = (int)arg_long(argc, argv, "--reps", 5);
    int warmups = (int)arg_long(argc, argv, "--warmups", 2);
    uint64_t steps = (uint64_t)arg_long(argc, argv, "--steps", 1 << 23);
    const char *qos_s = arg_get(argc, argv, "--qos", "none");
    int qos = qos_from_name(qos_s);

    if (arg_flag(argc, argv, "--header"))
        printf("bench,mode,bytes,stride,nodes,qos_req,qos_actual,rep,steps,ns_per_load,minflt_timed,checksum,cycles_per_load,instr_per_load,super_share,ghz,cpu_ns\n");

    // QoS is set inside the thread that does the work, before any measurement.
    if (set_thread_qos(qos) != 0) { fprintf(stderr, "set qos failed\n"); return 2; }

    char *buf = map_bytes(bytes);
    if (!buf) { fprintf(stderr, "mmap failed\n"); return 2; }
    size_t n;
    void *start = buf;
    if (paged) {
        size_t pages = bytes / 16384, *offs = malloc((pages + 1) * sizeof(size_t));
        stride = 16384;
        n = offs ? chase_build_paged_rand(buf, pages, 12345, offs) : 0;
        if (!n) { fprintf(stderr, "build failed\n"); return 2; }
        if (!chase_verify_paged(buf, pages, offs)) { fprintf(stderr, "FATAL: chase is not a single full cycle\n"); return 3; }
        start = buf + offs[0];
        free(offs);
    } else {
        n = chase_build(buf, bytes, stride, mode, 12345);
        if (!n) { fprintf(stderr, "build failed\n"); return 2; }
        if (!chase_verify(buf, stride, n)) { fprintf(stderr, "FATAL: chase is not a single full cycle\n"); return 3; }
    }

    uint64_t cs = 0;
    // Warmups (excluded). The first also sizes `steps` so each timed region is >= 20 ms,
    // which is >> the 41.7 ns timer tick.
    void *p = start;
    for (int w = 0; w < warmups; w++) {
        uint64_t a = now_ns();
        p = chase_run(p, steps);
        uint64_t el = now_ns() - a;
        if (w == 0 && el < 20000000ULL && steps < (1ULL << 28)) {
            double scale = 20000000.0 / (double)(el ? el : 1);
            steps = (uint64_t)(steps * (scale > 64 ? 64 : scale)) + 1;
            if (steps > (1ULL << 28)) steps = 1ULL << 28;
        }
    }
    for (int r = 0; r < reps; r++) {
        long f0 = minor_faults();
        Counts c0 = read_counts();
        uint64_t a = now_ns();
        p = chase_run(p, steps);
        uint64_t el = now_ns() - a;
        Counts c1 = read_counts();
        long f1 = minor_faults();
        Interval iv = interval_counts(c0, c1);
        sink_ptr(p);
        cs += (uint64_t)((char *)p - buf);
        printf("chase,%s,%zu,%zu,%zu,%s,%d,%d,%llu,%.4f,%ld,%llu,%.4f,%.4f,%.4f,%.4f,%.0f\n", mode_s, bytes, stride, n, qos_s,
               get_thread_qos(), r, (unsigned long long)steps, (double)el / steps, f1 - f0,
               (unsigned long long)cs, iv.cycles / steps, iv.instructions / steps, iv.super_share, iv.ghz, iv.cpu_ns);
    }
    return 0;
}
