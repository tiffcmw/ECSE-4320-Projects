// Sanity and correctness checks. Exit code 0 = all pass.
#include "../src/chase_core.h"
#include "../src/bw_kernels.h"
#include <assert.h>

static int fails = 0;
#define CHECK(c, msg) do { if (!(c)) { printf("FAIL: %s\n", msg); fails++; } else printf("ok:   %s\n", msg); } while (0)

int main(void) {
    // 1. Random chase is a single full cycle for several sizes/strides/seeds.
    size_t sizes[] = { 4096, 65536, 1 << 20, 16 << 20 };
    size_t strides[] = { 128, 16384 };
    for (int si = 0; si < 4; si++)
        for (int st = 0; st < 2; st++) {
            if (sizes[si] / strides[st] < 2) continue;
            char *b = map_bytes(sizes[si]);
            size_t n = chase_build(b, sizes[si], strides[st], CHASE_RANDOM, 1 + si * 7 + st);
            char m[96]; snprintf(m, sizeof m, "random single cycle bytes=%zu stride=%zu n=%zu", sizes[si], strides[st], n);
            CHECK(n > 0 && chase_verify(b, strides[st], n), m);
            munmap(b, sizes[si]);
        }

    // 2. Sequential chase is also a single cycle.
    {
        char *b = map_bytes(1 << 20);
        size_t n = chase_build(b, 1 << 20, 128, CHASE_SEQ, 0);
        CHECK(chase_verify(b, 128, n), "seq single cycle");
        munmap(b, 1 << 20);
    }

    // 3. The verifier rejects a broken permutation (two disjoint cycles).
    {
        char *b = map_bytes(65536);
        size_t n = chase_build(b, 65536, 128, CHASE_SEQ, 0);
        *(void **)(b + (n / 2 - 1) * 128) = b;  // short-circuits back to node 0
        CHECK(!chase_verify(b, 128, n), "verifier rejects short cycle");
        munmap(b, 65536);
    }

    // 4. Traversal returns to start after exactly n steps (checksum known-answer).
    {
        char *b = map_bytes(1 << 20);
        size_t n = chase_build(b, 1 << 20, 128, CHASE_RANDOM, 99);
        CHECK(chase_run(b, n) == b, "n steps returns to start");
        CHECK(n < 2 || chase_run(b, n - 1) != b, "n-1 steps does not return to start");
        munmap(b, 1 << 20);
    }

    // 5. Stats: known answers.
    {
        double v[5] = { 5, 1, 3, 2, 4 };
        Stats s = compute_stats(v, 5);
        CHECK(s.min == 1 && s.max == 5 && s.median == 3 && s.q1 == 2 && s.q3 == 4, "stats median/IQR known answer");
    }

    // 6. Clock monotonic and non-trivially advancing.
    {
        uint64_t a = now_ns(), b = now_ns();
        CHECK(b >= a, "clock monotonic");
        volatile uint64_t x = 0; uint64_t t0 = now_ns();
        for (int i = 0; i < 2000000; i++) x += i;
        CHECK(now_ns() > t0, "clock advances over work");
    }

    // 7. QoS round trip inside the calling thread.
    {
        CHECK(set_thread_qos(QOS_CLASS_UTILITY) == 0 && get_thread_qos() == QOS_CLASS_UTILITY, "qos set/get utility");
        CHECK(set_thread_qos(QOS_CLASS_USER_INTERACTIVE) == 0 && get_thread_qos() == QOS_CLASS_USER_INTERACTIVE, "qos set/get interactive");
    }

    // 8. Bandwidth kernels: both line orders XOR to the scalar reference, and the
    //    random order visits every line (a skipped or repeated line changes the XOR).
    {
        size_t sizes_bw[] = { 1024, 16384, 1 << 20, 8 << 20 };
        for (int si = 0; si < 4; si++) {
            size_t bytes = sizes_bw[si];
            uint64_t *w = map_bytes(bytes), ref = 0;
            for (size_t i = 0; i < bytes / 8; i++) { w[i] = (i + 1) * 0x9E3779B97F4A7C15ULL; ref ^= w[i]; }
            char m[96]; snprintf(m, sizeof m, "read_seq and read_rand match scalar XOR, bytes=%zu", bytes);
            CHECK(read_seq((uint8_t *)w, bytes / 128) == ref && read_rand((uint8_t *)w, bytes / 128) == ref, m);
            munmap(w, bytes);
        }
        double a[64], b[64], c[64];
        for (int i = 0; i < 64; i++) { b[i] = i; c[i] = 2 * i; }
        triad(a, b, c, 64, 3.0);
        int ok = 1;
        for (int i = 0; i < 64; i++) ok &= a[i] == 7.0 * i;
        CHECK(ok, "triad known answer");
    }

    // 9. Paged TLB layout is a single cycle over all pages, and a broken one is rejected.
    {
        size_t pages = 1024, *offs = malloc(pages * sizeof(size_t));
        char *b = map_bytes(pages * 16384);
        CHECK(chase_build_paged_rand(b, pages, 7, offs) == pages && chase_verify_paged(b, pages, offs), "paged_rand single cycle");
        *(void **)(b + offs[5]) = b + offs[5];
        CHECK(!chase_verify_paged(b, pages, offs), "paged verifier rejects self loop");
        munmap(b, pages * 16384);
        free(offs);
    }

    // 10. Counter interface known answers, needed before any counter column is used:
    //     a dependent 64-bit add chain is 1 cycle per add, and a chase step is
    //     3 instructions (ldr, subs, b.ne).
    {
        uint64_t x = 1, iters = 4000000;
        Counts c0 = read_counts();
        for (uint64_t i = 0; i < iters; i++) {
            __asm__ volatile(".rept 64\n add %0, %0, #1\n .endr" : "+r"(x));
        }
        Interval iv = interval_counts(c0, read_counts());
        double cpa = iv.cycles / (64.0 * iters);
        printf("      add chain: %.3f cycles/add, %.2f GHz, super share %.3f\n", cpa, iv.ghz, iv.super_share);
        CHECK(iv.valid && cpa > 0.9 && cpa < 1.1, "counters: dependent add costs 1 cycle (within 10%)");
        char *b = map_bytes(65536);
        chase_build(b, 65536, 128, CHASE_RANDOM, 3);
        c0 = read_counts();
        void *p = chase_run(b, 50000000);
        iv = interval_counts(c0, read_counts());
        sink_ptr(p);
        printf("      chase: %.3f instructions/step, %.3f cycles/step\n", iv.instructions / 5e7, iv.cycles / 5e7);
        CHECK(iv.instructions / 5e7 > 2.95 && iv.instructions / 5e7 < 3.05, "counters: chase step is 3 instructions");
        munmap(b, 65536);
    }

    printf(fails ? "%d FAILED\n" : "all tests passed\n", fails);
    return fails != 0;
}
