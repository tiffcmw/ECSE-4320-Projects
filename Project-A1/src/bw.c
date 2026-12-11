// Bandwidth benchmark (Mechanism 1, interaction E3b).
// One invocation = one configuration; prints one CSV row per repetition.
// Args: --kernel read_seq|read_rand|triad --bytes N --reps R --warmups W --qos NAME --header
// GB/s = decimal GB per second. N must be a power of two for the read kernels.
#include "bw_kernels.h"

int main(int argc, char **argv) {
    const char *kernel = arg_get(argc, argv, "--kernel", "read_seq");
    size_t bytes = (size_t)arg_long(argc, argv, "--bytes", 1 << 24);
    int reps = (int)arg_long(argc, argv, "--reps", 5);
    int warmups = (int)arg_long(argc, argv, "--warmups", 2);
    const char *qos_s = arg_get(argc, argv, "--qos", "none");
    if (arg_flag(argc, argv, "--header"))
        printf("bench,kernel,bytes,qos_req,qos_actual,rep,passes,gbps,minflt_timed,checksum,bytes_per_cycle,super_share,ghz,cpu_ns\n");
    if (set_thread_qos(qos_from_name(qos_s)) != 0) { fprintf(stderr, "set qos failed\n"); return 2; }

    int is_triad = !strcmp(kernel, "triad"), is_seq = !strcmp(kernel, "read_seq"), is_rand = !strcmp(kernel, "read_rand");
    if (!is_triad && !is_seq && !is_rand) { fprintf(stderr, "unknown kernel\n"); return 2; }
    size_t nlines = bytes / LINE_BYTES;
    if (!is_triad && (nlines < 8 || (nlines & (nlines - 1)))) { fprintf(stderr, "bytes must be a power of two\n"); return 2; }
    uint8_t *buf = map_bytes(bytes);
    if (!buf) { fprintf(stderr, "mmap failed\n"); return 2; }
    // Fill with distinct words: first-touches every page and makes the checksum meaningful.
    uint64_t *w64 = (uint64_t *)buf;
    for (size_t i = 0; i < bytes / 8; i++) w64[i] = (i + 1) * 0x9E3779B97F4A7C15ULL;
    size_t tn = bytes / 3 / 8;  // triad: three arrays of tn doubles
    double *ta = (double *)buf, *tb = ta + tn, *tc = tb + tn;
    if (is_triad) for (size_t i = 0; i < tn; i++) { ta[i] = 0; tb[i] = 1.0; tc[i] = 2.0; }

    // Bytes of traffic per pass (triad uses the STREAM convention: 2 reads + 1 write).
    double bytes_per_pass = is_triad ? (double)tn * 24 : (double)bytes;

    uint64_t cs = 0, passes = 1;
#define ONE_PASS() do { \
        if (is_seq) cs += read_seq(buf, nlines); \
        else if (is_rand) cs += read_rand(buf, nlines); \
        else { triad(ta, tb, tc, tn, 3.0); sink_ptr(ta); cs += (uint64_t)ta[tn / 2]; } } while (0)

    for (int w = 0; w < warmups; w++) {
        uint64_t a = now_ns();
        for (uint64_t k = 0; k < passes; k++) ONE_PASS();
        uint64_t el = now_ns() - a;
        if (w == 0 && el < 25000000ULL) passes = (uint64_t)(25000000.0 / (el ? el : 1)) + 1;  // timed region >= 25 ms
    }
    for (int r = 0; r < reps; r++) {
        long f0 = minor_faults();
        Counts c0 = read_counts();
        uint64_t a = now_ns();
        for (uint64_t k = 0; k < passes; k++) ONE_PASS();
        uint64_t el = now_ns() - a;
        Counts c1 = read_counts();
        long f1 = minor_faults();
        Interval iv = interval_counts(c0, c1);
        sink_u64(cs);
        double total = bytes_per_pass * passes;
        printf("bw,%s,%zu,%s,%d,%d,%llu,%.3f,%ld,%llu,%.3f,%.4f,%.4f,%.0f\n", kernel, bytes, qos_s, get_thread_qos(), r,
               (unsigned long long)passes, total / (double)el, f1 - f0, (unsigned long long)cs,
               iv.valid ? total / iv.cycles : 0.0, iv.super_share, iv.ghz, iv.cpu_ns);
    }
    return 0;
}
