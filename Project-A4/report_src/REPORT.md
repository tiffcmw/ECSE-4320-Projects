<div class="title">A Concurrent Hash Table on an Apple M5 Max</div>
<div class="subtitle">ECSE 4320/6320 Advanced Computer Systems, Track A Project A4</div>
<div class="date">December 11, 2026</div>
<div class="date">Tiffany Cheng</div>

# Summary

A chained hash table (64-bit keys, 16-byte values) was written in C and run with one global mutex and with 1024 lock stripes. The two are the same code with a different lock count. All performance numbers come from one run of the final code on 11 December 2026 (10:47 to 10:59).

- **Global mutex (measured).** At 18 threads it was slower than at 1 thread in every workload and size (0.06 to 0.33 of the 1-thread rate).
- **Striping (measured).** Mixed 70/30, N = 2^14: 127 M ops/s at 6 threads and 111 at 18, against 14.1 and 10.8 for the global mutex. At 18 threads p99 latency was 333 ns against 46.0 us.
- **Limits (measured).** With 1024 stripes, throughput fell 12% to 34% from 6 to 8 threads (lookup, mixed, update; all sizes), as threads left the six Super cores. This is not a ceiling for striping: with 4096 stripes, mixed at N = 2^20 ran at 170 M ops/s on 18 threads against 124 on 6. Insert-only never beat its 1-thread rate at N = 2^14 and 2^17.
- **False sharing (measured).** Per-thread fetch-add counters 8 B apart were up to 21x slower than 128 B apart. Counters 64 B apart cost almost nothing up to 6 threads but 2.5x at 18.
- **Pitfall found (measured).** `malloc` inside the critical section dominated some write results: striped update at 2 threads, N = 2^14, ran at 16.5 M ops/s with `malloc` and 48.5 with a per-thread node cache.

Statements are marked **measured** (read from saved data), **inferred** (a mechanism that fits the data but was not observed directly) or **hypothesis** (untested). **No last-level-cache or coherence-miss counters were collected**, so every coherence explanation is inferred. Predictions are in `docs/HYPOTHESES.md`.

# 1. Setup and method

<div class="cap tcap">Table 1. Hardware, software and run conditions (captured in <code>data/env/</code>).</div>

| Item | Value |
|---|---|
| Machine | MacBook Pro (Mac17,6), Apple M5 Max, 36 GB unified memory |
| Cores | 6 "Super" and 12 "Performance" cores; each group of 6 shares an L2 (16 MB Super, 8 MB Performance); 128 B lines, 16 KB pages |
| SMT, pinning | No SMT. macOS cannot pin threads; every thread asks for QoS user-interactive, a hint |
| OS | macOS 27.0.1 (build 26A434), bare metal |
| Compiler and flags | Apple clang 21.0.0; `-std=c11 -O3 -mcpu=native`; sanitizer builds `-O1 -g` |
| Frequency | AC power, `powermode 0`; macOS has no governor or fixed-frequency setting |
| Repetitions | 5 (scaling, insert, stripes, counters, growth, allocator, false sharing), 9 (lock padding, size counter), 3 (latency); configurations shuffled within each repetition; medians reported |
| Host state | Not idle: iPhone Mirroring was closed before measuring, other desktop applications stayed open (no process list was saved), about 28 GB of swap in use; no thermal pressure in 2,644 runs. Median interquartile range of scaling results 1.3%, worst 30%. 52 configurations were measured by more than one experiment: their medians differ by 1.2% typically, by more than 3% in 10 cases and by up to 13% (Section 7) |

**Workloads.** A table is pre-filled with N = 2^14, 2^17 or 2^20 keys into N buckets; operations draw keys uniformly from 2N keys, so half of lookups hit and size stays near N. *Lookup*: 100% find. *Mixed*: 70% find, 15% insert, 15% erase. *Update*: 50% insert, 50% erase. *Insert*: fill an empty table with N distinct keys, repeated until 2^21 inserts. Each thread draws from its own seeded generator, **the same stream for both strategies**. Threads 1, 2, 4, 6, 8, 12, 16, 18.

**Timing.** Threads are created and parked before the clock starts. Steady workloads warm up for 50 ms and count for 200 ms; insert rounds run from the release of waiting threads to the last thread's finish. A separate run times every 8th operation for latency: a **percentile of single operations**, including any lock wait or preemption, quantized to the 41.7 ns clock tick. The cost of the two clock reads is below one tick. Values of one or two ticks cannot be told apart.

**Counters.** Cycles, instructions, user and kernel time, split by core type, come from `thread_selfcounts`, a private Darwin call; context switches from `getrusage`. macOS has no `perf`. Instruments is installed (Xcode, reached with `DEVELOPER_DIR`), and its "CPU Counters" template records a run of this benchmark, but started from the command line it records cycle bottleneck categories, not cache misses. A template with its L1 miss mode was not set up (`data/env/instruments_check.txt`), so **no cache-miss or coherence counts were collected**. Lock contention was counted in extra runs that try the lock before blocking.

**Capacity control.** Lookups also run with no locking at all, which is safe because nothing writes. It shows what the machine can do with the same memory accesses, slower cores included.

# 2. Design and correctness

The API is `ht_insert`, `ht_find`, `ht_erase` and `ht_size`. **Global** is the table created with 1 lock, **striped** with 1024; hash, layout, node allocation, lock type (`pthread_mutex_t`, default attributes) and workload are identical. Each lock and its key count sit alone on a 128 B line. The size is kept as one count per lock; `ht_size` takes every lock, so it returns the exact size at one instant. An insert that pushes the table past two keys per bucket doubles it. Benchmark tables have a **fixed capacity**; resizing is tested separately (Section 9).

<div class="cap tcap">Table 2. Invariants and rules (documented in <code>src/htable.h</code>).</div>

| Rule | Statement |
|---|---|
| I1 | Lock count and bucket count are powers of two, buckets at least as many as locks; the lock count never changes |
| I2 | A key with hash h is in bucket h mod buckets, guarded by lock h mod locks; by I1 this lock is the same before and after a resize |
| I3 | A key appears at most once |
| I4 | Each lock's count equals the number of nodes in its buckets |
| I5 | The bucket array and its size are read only under some lock and changed only under all locks |
| Lock order | A one-key operation holds one lock and takes no other. Resize and `ht_size` start with no lock and take all locks in ascending order. A resizing insert first drops its own lock |
| Deadlock | Follows from the order above: no cycle of waiting threads can form. Mutexes are not recursive and no table function calls another while holding a lock |
| Memory safety | Chains are walked only under the lock and `ht_find` copies the value out, so no node pointer escapes; an erased node can be reused at once. The old array is freed under all locks. `ht_destroy` needs a quiescent table |

**Node cache.** An erased node goes to a list private to the erasing thread and is reused by its next insert; Section 8 compares plain `malloc`.

**Stress tests** run 2, 8 and 18 threads with 1, 16 and 1024 locks, starting from tiny tables so that resizes happen during operations. (A) Each thread owns a key set and every return value and final value is compared with a private sequential reference. (B) All threads share 128 keys: for each key, successful inserts minus successful erases must be 0 or 1 and equal its presence; values carry their key, so a torn value is detected. (C) `ht_size` is read while writers add and remove one key each, and must stay within bounds. (D) The table grows under inserts while `ht_size` must never decrease. All invariants are checked at the end.

**Measured:** 360 multithreaded runs with 1,952 resizes and 107 million checks passed; the same tests are clean under ThreadSanitizer (108 runs) and AddressSanitizer with UBSan (108 runs). Apple's AddressSanitizer does not check for leaks. Helgrind does not run on this system.

# 3. Thread scaling

**Expectation (H1 to H4).** The global mutex is slower at 18 threads than at 1 everywhere. At 1 thread the strategies are within 10%. Striped lookup reaches at least 4x at 6 threads and 50 to 90% of the no-lock rate at 18. At 18 threads striped speedup ranks lookup, then mixed, then update.

![Figure 1. Throughput against threads (log scale). The dotted line marks 6 threads, the number of Super cores. Bands: interquartile range.](../plots/scaling.png){width=80%}

<div class="cap tcap">Table 3. Throughput in million operations/s (median of 5). N is the number of keys.</div>

| Workload | N | Global 1t | 6t | 18t | Striped 1t | 6t | 18t | No lock 1 / 6 / 18t |
|---|---|---|---|---|---|---|---|---|
| lookup | 2^14 | 57.1 | 16.9 | 19.0 | 56.0 | 183 | 177 | 63.2 / 346 / 950 |
| lookup | 2^17 | 46.9 | 14.9 | 15.7 | 46.5 | 183 | 194 | 53.0 / 288 / 857 |
| lookup | 2^20 | 29.5 | 10.4 | 8.05 | 28.9 | 139 | 163 | 35.2 / 200 / 456 |
| mixed | 2^14 | 49.2 | 14.1 | 10.8 | 47.9 | 127 | 111 |  |
| mixed | 2^17 | 39.1 | 12.5 | 10.0 | 38.8 | 131 | 116 |  |
| mixed | 2^20 | 25.1 | 8.62 | 7.13 | 25.1 | 114 | 117 |  |
| update | 2^14 | 46.6 | 12.5 | 6.48 | 45.0 | 77.1 | 66.6 |  |
| update | 2^17 | 36.8 | 13.1 | 6.25 | 36.3 | 88.3 | 69.1 |  |
| update | 2^20 | 23.3 | 8.90 | 6.01 | 23.2 | 85.8 | 77.0 |  |
| insert | 2^14 | 110 | 12.8 | 6.98 | 105 | 76.0 | 59.1 |  |
| insert | 2^17 | 89.3 | 15.7 | 6.60 | 87.3 | 59.8 | 58.3 |  |
| insert | 2^20 | 52.7 | 15.1 | 6.97 | 50.5 | 78.7 | 60.5 |  |

**Result (measured).** At 1 thread the two differ by at most 4%. The global mutex loses throughput as soon as a second thread arrives. Striped beats it at 18 threads by 8.5x to 20.2x. Striped lookup reaches 3.28x, 3.94x and 4.82x at 6 threads for the three sizes, and at 18 threads only 19%, 23% and 36% of the no-lock rate. At 18 threads speedup ranks lookup (3.17x at N = 2^14), mixed (2.33x), update (1.48x), and likewise at the other sizes.

**Verdicts.** H1 and H2 **supported**. H3 **refuted**: 4x at 6 threads was reached only at N = 2^20, and the share of the no-lock rate was far below 50% at every size. H4 **supported**.

**Where striping does not help (measured).** Insert-only runs at 105 M/s on 1 thread and at best 76.0 on more (N = 2^14); 87.3 against 63.1 at 2^17. Only at 2^20 do threads pay: 50.5 to 78.7. The 1-thread rate is high because its nodes were reserved in order beforehand, while with more threads each insert must fetch lock and bucket lines that another core has just written (**inferred**).

# 4. Contention and coherence

<div class="cap tcap">Table 4. Mixed workload, N = 2^14. Super: share of all thread cycles on Super cores (per thread: lowest to highest). Cycles and instructions per operation (including kernel), share of CPU time in the kernel, context switches per 1,000 operations.</div>

| Threads | Super (striped) | Per thread | Global: cyc | instr | kernel | csw | Striped: cyc | instr | kernel | csw |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 100% | 100% to 100% | 87.9 | 174 | 0% | 0.002 | 90.1 | 174 | 0% | 0.002 |
| 2 | 100% | 100% to 100% | 339 | 471 | 51% | 16.4 | 122 | 177 | 2% | 0.17 |
| 6 | 100% | 100% to 100% | 1,430 | 871 | 78% | 32.2 | 196 | 185 | 4% | 0.569 |
| 8 | 81% | 79% to 82% | 2,190 | 765 | 86% | 24.0 | 363 | 209 | 12% | 1.97 |
| 18 | 36% | 33% to 39% | 6,321 | 774 | 95% | 21.8 | 623 | 229 | 28% | 2.30 |

**The global mutex is a software contention point (measured).** From 1 to 6 threads, mixed N = 2^14, cycles per operation go from 87.9 to 1,430, kernel time reaches 78% and context switches 32.2 per 1,000 operations. Waiting threads sleep and must be woken; with 18 threads kernel time is 95%. Each hand-over also moves the lock word and the data it protects to another core (**inferred**).

**Striped locking trades that for line movement (inferred).** With 1024 stripes, contention is rare (0.31% of acquisitions at 6 threads, 0.76% at 18), yet cycles per operation rise from 90.1 to 196 at 6 threads with almost the same instruction count (174 and 185). At 18 threads the waits that remain still matter: kernel time is 28%. Even a lookup writes its lock, so the lock's line, and for writes the bucket and node lines, must be fetched from whichever core wrote it last. The no-lock control, which writes nothing shared, keeps scaling.

**The step from 6 to 8 threads with 1024 stripes (measured, mechanism inferred).** Up to 6 threads all work ran on Super cores (100%); at 8 the share is 81%. With 1024 stripes, mixed throughput drops from 127 to 83.3 M/s and cycles per operation rise from 196 to 363, while no-lock lookups still gain (346 to 459). Work on Performance cores runs under another L2, so written lines must now cross between core groups, which is likely much slower than moving within one. At 18 threads each thread spent 33% to 39% of its cycles on Super cores: threads migrate, so no thread had a fixed core type.

## Stripe count

**Expectation (H7).** At 18 threads mixed throughput rises with the stripe count to about 256 and changes less than 10% from 1024 to 4096; the contended share falls roughly as 1/stripes.

![Figure 2. Mixed workload against the number of stripes.](../plots/stripes.png){width=86%}

<div class="cap tcap">Table 5. Mixed workload against stripe count: million operations/s, and in brackets the share of lock acquisitions that found the lock held (from separate instrumented runs).</div>

| Stripes | 2^14, 6t | 2^14, 18t | 2^20, 6t | 2^20, 18t |
|---|---|---|---|---|
| 1 | 14.2 (5.53%) | 10.6 (3.98%) | 8.86 (7.08%) | 7.08 (5.61%) |
| 4 | 20.2 (8.94%) | 11.6 (6.00%) | 14.0 (10.07%) | 9.23 (7.43%) |
| 16 | 35.0 (5.98%) | 16.5 (4.23%) | 27.9 (5.52%) | 14.9 (4.51%) |
| 64 | 64.2 (1.91%) | 29.0 (2.48%) | 52.9 (2.42%) | 28.3 (2.46%) |
| 256 | 97.2 (0.82%) | 57.4 (1.43%) | 86.1 (0.83%) | 58.5 (1.38%) |
| 1,024 | 127 (0.31%) | 112 (0.76%) | 111 (0.30%) | 123 (0.70%) |
| 4,096 | 141 (0.06%) | 151 (0.26%) | 124 (0.07%) | 170 (0.14%) |

**Result and verdict (measured).** Throughput kept rising: 4096 stripes beat 1024 by 11% to 39% in the four cases. From 64 stripes up the contended share falls steeply; below that it does not, because a thread that finds a global lock held goes to sleep, which lets the running thread take it again and again uncontended (**inferred**). H7 is **refuted** on throughput and holds only at high stripe counts for contention. The padded lock array grows to 512 KB at 4096 stripes without cancelling the gain; larger counts were not measured. The counting runs are slower than the throughput runs, so the shares are indicative.

**The 6-thread peak depends on the stripe count (measured).** In this experiment mixed at N = 2^14 with 1024 stripes is clearly faster on 6 threads than on 18 (127 against 112 M/s). With 4096 stripes the medians reverse (141 against 151), though single runs overlap, so the safe reading is that the peak is gone. At 2^20, 18 threads are slightly ahead with 1024 stripes (111 to 123) and clearly ahead with 4096 (124 to 170). At 2^14 and 18 threads, going from 1024 to 4096 stripes cuts kernel time from 29% to 7%. So part of the shortfall of 18 threads at 1024 stripes is lock waiting that more stripes remove, and the move to Performance cores does not by itself rule out a gain (**inferred**). 4096 stripes were not run at 8 threads, so whether the step from 6 to 8 remains there is unknown.

# 5. Amdahl's Law and unequal cores

**Expectation (H5, H6).** Striped throughput falls as N grows, and its speedup at 18 threads is higher at 2^20 than at 2^14. The no-lock control gains less than 3x from 6 to 18 threads, so fitting against thread count overstates the serial fraction.

Amdahl's Law S = 1/(s + (1 - s)/p) assumes p equal processors. Here the added 12 are a different core type, so p is replaced by the measured capacity C(p) of the no-lock control: C(18) is 13.0 to 16.2.

![Figure 3. Speedup with 1024 stripes, the capacity curve, and Amdahl fits made on 1 to 6 threads only and extrapolated.](../plots/speedup.png){width=86%}

<div class="cap tcap">Table 6. Amdahl fits, 1/S = s + (1 - s)/C. C is the no-lock lookup speedup at the same thread count and N (the capacity curve); for mixed and update it is an approximation. RMS error of S in brackets.</div>

| Striped workload | N | s, fit to 1 to 6t | S(18) measured | S(18) predicted by that fit | s, all points (RMS) | s against thread count | Global mutex s |
|---|---|---|---|---|---|---|---|
| lookup | 2^14 | 0.164 | 3.17 | 4.56 | 0.264 (0.42) | 0.274 | 3.6 |
| lookup | 2^17 | 0.079 | 4.17 | 7.37 | 0.181 (0.60) | 0.192 | 3.4 |
| lookup | 2^20 | 0.046 | 5.62 | 8.37 | 0.089 (0.54) | 0.107 | 3.7 |
| mixed | 2^14 | 0.288 | 2.33 | 2.98 | 0.390 (0.31) | 0.398 | 4.5 |
| mixed | 2^17 | 0.132 | 2.99 | 5.39 | 0.258 (0.48) | 0.268 | 3.8 |
| mixed | 2^20 | 0.065 | 4.67 | 7.29 | 0.123 (0.56) | 0.140 | 3.6 |
| update | 2^14 | 0.588 | 1.48 | 1.63 | 0.673 (0.17) | 0.677 | 6.1 |
| update | 2^17 | 0.293 | 1.90 | 2.97 | 0.453 (0.32) | 0.460 | 4.8 |
| update | 2^20 | 0.138 | 3.33 | 4.88 | 0.213 (0.42) | 0.228 | 3.7 |

**Result (measured; all striped fits use 1024 stripes).** From 6 to 18 threads the no-lock control gains 2.7x, 3.0x and 2.3x. A fit made on the Super cores overpredicts the 18-thread speedup by 10% to 81%. For the global mutex the fitted s is 3.4 to 6.1, above 1.

**Interpretation.** s is not the size of a serial section of code here. It is one fitted number that lumps together lock waits, sleeps and wake-ups, and line movement (**inferred**). That is also why one value cannot cover both sides of the step at 8 threads seen with 1024 stripes. A value above 1 means Amdahl's Law cannot describe the global mutex at all: it predicts that extra threads never hurt. Capacity-based and thread-count fits differ little (0.264 against 0.274 for lookup at 2^14) because the striped table is far below either limit.

**Why s is smaller for larger tables (inferred).** One thread runs mixed operations at 47.9 M/s at N = 2^14 and 25.1 at 2^20: in the larger table, more of each operation is spent waiting for buckets and nodes to arrive from memory. Different threads can wait for memory at the same time, so this added time scales. The chance of finding a lock held does not grow with it (0.76% and 0.70% at 18 threads). The costs of sharing are therefore a smaller part of each operation, and the fitted s falls from 0.390 to 0.123 (mixed, all points).

**Verdicts.** H5 **partly refuted**: speedup is higher at 2^20, but throughput does not fall steadily with N (mixed at 18 threads: 111, 116, 117). H6 **supported**, with the small practical difference just noted.

# 6. Tail latency

**Expectation (H8).** At 18 threads, mixed, the global p99 is at least 10x the striped p99.

![Figure 4. Median and p99 latency, mixed workload (log scale).](../plots/latency.png){width=86%}

<div class="cap tcap">Table 7. Latency of single operations (every 8th timed; median over 3 runs of each percentile). The clock ticks every 41.7 ns.</div>

| Workload | N | t | Global p50 | p95 | p99 | p99.9 | Striped p50 | p95 | p99 | p99.9 |
|---|---|---|---|---|---|---|---|---|---|---|
| lookup | 2^14 | 6 | 42 ns | 2.2 us | 10.8 us | 23.8 us | 42 ns | 83 ns | 83 ns | 167 ns |
| lookup | 2^14 | 18 | 42 ns | 1.5 us | 25.6 us | 181.3 us | 83 ns | 125 ns | 208 ns | 3.8 us |
| lookup | 2^17 | 6 | 42 ns | 2.6 us | 11.4 us | 24.1 us | 42 ns | 83 ns | 83 ns | 167 ns |
| lookup | 2^17 | 18 | 42 ns | 2.0 us | 34.0 us | 191.9 us | 83 ns | 125 ns | 208 ns | 3.3 us |
| lookup | 2^20 | 6 | 42 ns | 3.9 us | 13.6 us | 27.5 us | 42 ns | 83 ns | 167 ns | 1.4 us |
| lookup | 2^20 | 18 | 42 ns | 5.5 us | 73.0 us | 251.9 us | 83 ns | 167 ns | 250 ns | 7.6 us |
| mixed | 2^14 | 6 | 42 ns | 2.6 us | 12.0 us | 27.2 us | 42 ns | 83 ns | 125 ns | 1.3 us |
| mixed | 2^14 | 18 | 42 ns | 2.6 us | 46.0 us | 244.6 us | 83 ns | 208 ns | 333 ns | 15.1 us |
| mixed | 2^17 | 6 | 42 ns | 2.9 us | 12.8 us | 26.2 us | 42 ns | 83 ns | 125 ns | 1.3 us |
| mixed | 2^17 | 18 | 42 ns | 3.2 us | 51.3 us | 257.9 us | 83 ns | 208 ns | 292 ns | 14.0 us |
| mixed | 2^20 | 6 | 42 ns | 4.7 us | 15.8 us | 32.8 us | 42 ns | 125 ns | 208 ns | 1.9 us |
| mixed | 2^20 | 18 | 83 ns | 6.2 us | 72.5 us | 257.0 us | 83 ns | 208 ns | 333 ns | 14.4 us |
| update | 2^14 | 6 | 42 ns | 2.8 us | 12.7 us | 27.8 us | 83 ns | 125 ns | 167 ns | 3.3 us |
| update | 2^14 | 18 | 83 ns | 5.8 us | 71.5 us | 348.2 us | 167 ns | 250 ns | 2.8 us | 18.7 us |
| update | 2^17 | 6 | 42 ns | 3.0 us | 13.3 us | 29.5 us | 83 ns | 125 ns | 167 ns | 3.2 us |
| update | 2^17 | 18 | 83 ns | 6.0 us | 77.2 us | 353.1 us | 167 ns | 292 ns | 3.0 us | 19.0 us |
| update | 2^20 | 6 | 42 ns | 4.7 us | 15.4 us | 30.8 us | 83 ns | 125 ns | 208 ns | 3.4 us |
| update | 2^20 | 18 | 83 ns | 8.8 us | 87.2 us | 297.6 us | 125 ns | 292 ns | 1.4 us | 18.6 us |

**Result (measured).** H8 **supported**: the p99 ratio is 138x, 176x and 218x for the three sizes. The global **median** stays at one or two ticks and is not worse than striped: a thread that holds a free mutex proceeds quickly while the others sleep. Only the tail shows the wait, so a median alone would be misleading. Striped p99.9 still reaches 15.1 us at 18 threads, long enough to be a sleep or preemption (**inferred**).

# 7. False sharing

**Expectation (H9).** With 2 or more threads, counters 8 B apart are at least 5x slower than 128 B apart, 64 B apart still at least 2x slower, and 128 and 256 B within 10%.

![Figure 5. Time per increment of per-thread counters.](../plots/false_sharing.png){width=86%}

<div class="cap tcap">Table 8. Per-thread counters: ns per increment, by distance between counters and thread count.</div>

| Bytes apart | fetch-add 1t | 2t | 6t | 18t | load+store 1t | 2t | 6t | 18t |
|---|---|---|---|---|---|---|---|---|
| 8 | 1.53 | 11.04 | 35.40 | 27.29 | 1.03 | 1.15 | 1.44 | 1.60 |
| 32 | 1.53 | 11.00 | 9.96 | 19.98 | 1.03 | 1.15 | 1.25 | 1.49 |
| 64 | 1.53 | 1.63 | 1.68 | 4.09 | 1.03 | 1.09 | 1.11 | 1.42 |
| 128 | 1.53 | 1.62 | 1.66 | 1.66 | 1.03 | 1.09 | 1.11 | 1.25 |
| 256 | 1.53 | 1.63 | 1.66 | 1.66 | 1.03 | 1.09 | 1.11 | 1.25 |

**Result (measured).** With fetch-add, 8 B spacing costs 6.8x to 21x. 64 B spacing is within 1% of 128 B up to 6 threads, then 1.8x slower at 12 and 2.5x at 18. 256 B matches 128 B within 0.4%.

**Interpretation.** The data fit a 64 B unit of conflict inside one L2 group and a 128 B unit between groups (**inferred**). Padding to 128 B, the reported line size, is therefore right, while a test run on 6 threads would have concluded that 64 B is enough. A second trap: with a relaxed load followed by a store instead of fetch-add, 8 B spacing costs only 1.27x at 18 threads, so a counter test written that way would hardly show false sharing at all. H9 is **partly supported**: right at 8 and 256 B, right for 64 B only across groups.

## In the table: lock array and size counter

**Expectation (H10, H11).** Packing the locks changes throughput less than 10% with 1024 stripes and costs at least 10% with 16 stripes at 18 threads. One shared atomic size counter costs striped update at least 20% at 18 threads.

<div class="cap tcap">Table 9. Stripe locks one per 128 B line against packed (72 B apart). N = 2^14, million operations/s, median of 9.</div>

| Workload | Stripes | Threads | Padded | Packed | Change |
|---|---|---|---|---|---|
| lookup | 16 | 6 | 50.6 | 40.2 | -21% |
| lookup | 16 | 18 | 30.6 | 25.3 | -17% |
| lookup | 1024 | 6 | 182 | 143 | -22% |
| lookup | 1024 | 18 | 179 | 152 | -15% |
| mixed | 16 | 6 | 35.4 | 31.1 | -12% |
| mixed | 16 | 18 | 16.5 | 15.3 | -7% |
| mixed | 1024 | 6 | 128 | 113 | -11% |
| mixed | 1024 | 18 | 111 | 103 | -8% |

<div class="cap tcap">Table 10. A count per stripe against one shared atomic size counter. 1024 stripes, N = 2^14, median of 9.</div>

| Workload | Threads | Count per stripe | Shared counter | Change |
|---|---|---|---|---|
| update | 1 | 45.0 | 45.4 | 1% |
| update | 6 | 83.0 | 71.8 | -13% |
| update | 18 | 66.8 | 60.1 | -10% |
| mixed | 1 | 47.8 | 48.0 | 0% |
| mixed | 6 | 129 | 127 | -2% |
| mixed | 18 | 112 | 107 | -4% |

**Result and verdicts (measured).** Packing cost 22% (6 threads) and 15% (18) in lookup with 1024 stripes, 8% in mixed at 18; with 16 stripes at 18 threads 17% in lookup and 7% in mixed. H10 is **refuted** for 1024 stripes; for 16 stripes it holds in lookup and not in mixed. The packed layout (72 B apart) both shares lines between neighbouring locks and makes some mutexes straddle two lines; this experiment cannot separate the two (**inferred**). 

**Size counter (measured).** In update at 18 threads the shared counter was 10% slower: all its runs (59.7 to 63.9 M/s) were below all runs with a count per stripe (66.3 to 72.8), and three experiments agree on that baseline within 0.5%. At 6 threads the difference of 13% is **not established**. The same baseline (update, N = 2^14, 1024 stripes, 6 threads) measured 77.1, 83.0 and 86.8 M/s in the scaling, size-counter and allocator experiments, a spread of 13%, and single runs of the two designs overlap. In mixed at 18 threads the cost was 4%. A shared line that every writer updates would explain a cost (**inferred**), but it is modest here, and H11's 20% is **refuted**.

# 8. Pitfalls

## 8.1 Choosing the bucket before taking the lock

A natural way to write `insert` is to compute `&buckets[h % nbuckets]` and then lock the stripe. It is correct until the table can resize: another thread may replace the array in between, and the insert writes into freed memory or the wrong chain. The mistake is easy to miss in review and in any test that never resizes. It and an unprotected size counter were built as variants.

<div class="cap tcap">Table 11. Injected bugs (compile-time variants): ThreadSanitizer, and 20 runs of the stress test without it.</div>

| Bug | ThreadSanitizer | Plain runs | Crashed | Failed checks | Passed or hung |
|---|---|---|---|---|---|
| Bucket chosen before the lock is taken | race reported | 20 | 19 | 1 | 0 |
| Shared size updated outside any lock | race reported | 20 | 0 | 20 | 0 |

**Measured.** H13 **supported**: ThreadSanitizer reported both on its first run, and without it the stale bucket crashed 19 and failed checks in 1 of 20 runs; the size race failed checks in 20. The rule that prevents the first is I5.

## 8.2 The allocator inside the critical section (found in this work)

The first version called `malloc` for each new node while holding the lock. Striped update then ran slower on 2 threads than on 1. Call-stack samples of that case (`data/env/sample_*`) showed time in libmalloc's own lock and free lists: the table was striped but the allocator was shared. H14 was written before the node cache.

<div class="cap tcap">Table 12. Node cache / malloc, million operations/s.</div>

| Workload | N | Locks | 1t | 2t | 4t | 6t | 18t |
|---|---|---|---|---|---|---|---|
| update | 2^14 | striped | 44.5 / 36.0 | 48.5 / 16.5 | 64.6 / 55.6 | 86.8 / 72.1 | 66.4 / 62.7 |
| update | 2^14 | global | 46.6 / 37.3 | 18.3 / 13.0 | 13.2 / 8.13 | 12.6 / 7.42 | 6.51 / 4.60 |
| update | 2^20 | striped | 23.0 / 17.5 | 42.0 / 12.6 | 66.1 / 55.0 | 85.9 / 74.2 | 76.2 / 41.8 |
| update | 2^20 | global | 23.3 / 17.4 | 9.43 / 6.55 | 8.06 / 4.88 | 8.45 / 5.29 | 5.86 / 3.80 |
| mixed | 2^14 | striped | 47.8 / 43.8 | 69.7 / 43.5 | 100 / 49.2 | 127 / 121 | 111 / 98.8 |
| mixed | 2^14 | global | 49.1 / 45.2 | 21.3 / 18.3 | 15.0 / 11.9 | 14.5 / 11.7 | 10.8 / 9.09 |
| mixed | 2^20 | striped | 25.2 / 22.7 | 46.9 / 32.1 | 84.9 / 38.9 | 115 / 104 | 116 / 87.0 |
| mixed | 2^20 | global | 24.9 / 22.8 | 10.3 / 8.98 | 8.74 / 6.94 | 9.03 / 7.46 | 7.01 / 5.76 |

**Measured.** With 1024 stripes, update, N = 2^14, the cache gains 194% at 2 threads and 16% at 4; instructions per operation at 2 threads fall from 521 to 199. With the cache, update and mixed rise at every step from 1 to 6 threads. At 1 thread the cache is 24% faster in update. H14a is **supported at 2 threads only**, H14b **supported**, H14c **refuted**.

## 8.3 A benchmark that oversubscribed itself (found in this work)

In an earlier insert harness the main thread spun while 18 workers ran, 19 runnable threads on 18 cores. Short rounds waited for a time slice, and N = 2^14 on 18 threads read several times lower than with the fix. It looked like a scalability collapse of the table. The main thread now sleeps and the suite was rerun; the discarded data is in `data/raw/superseded/`.

# 9. Resizing under concurrency

**Expectation (H12).** Filling with resizing (striped, 6 threads) is at least 25% slower than filling a fixed table.

<div class="cap tcap">Table 13. Filling 786,432 keys: starting at 4,096 buckets and resizing, or into a fixed table. Million inserts/s.</div>

| Locks | Threads | Growing | Fixed, same final size | Fixed, 2^20 buckets | Growth slower by |
|---|---|---|---|---|---|
| global | 1 | 33.1 | 55.7 | 62.1 | 41% |
| global | 6 | 12.6 | 15.4 | 16.6 | 18% |
| global | 18 | 5.89 | 6.43 | 7.22 | 8% |
| striped | 1 | 35.1 | 54.1 | 62.0 | 35% |
| striped | 6 | 42.9 | 79.1 | 71.8 | 46% |
| striped | 18 | 39.3 | 65.0 | 62.4 | 40% |

**Measured.** The growing table made 7 resizes to 524,288 buckets with both strategies and was 46% slower than a fixed table of that size (striped, 6 threads): H12 **supported**. The fixed-table runs at 6 threads vary widely (interquartile range 60.6 to 79.5 M/s), but the growing table is at least 29% slower even against the lower quartile. A resize takes every lock and rehashes on one thread, so all other threads stop. That serial part is larger in relative terms for the striped table (40% slower at 18 threads) than for the global one (8%), which was already serial.

# 10. Recommendations

These cover only what was measured: this machine, uniform keys, 16-byte values.

- If 2 or more threads share the table, use striping, not one mutex. At 1 thread they cost the same.
- To fill a table (insert only) at N = 2^14 or 2^17, use one thread: 105 and 87.3 M inserts/s with 1024 stripes, against at best 76.0 and 63.1 with more. At 2^20 threads helped: 78.7 on 6 against 50.5 on 1. Measured with a pre-sized table and nodes reserved before timing.
- For the mixed workload, 4096 stripes were faster than 1024 at 6 and 18 threads.
- With 1024 stripes, mixed and update at N = 2^14 and 2^17 ran fastest on 6 of the thread counts tried. With 4096 stripes that advantage was gone in mixed at 2^14, and at 2^20 18 threads were clearly faster than 6, so choose the stripe count and thread count together, by measurement.
- Keep `malloc` out of the critical section, here with a per-thread node cache.
- Put each lock on its own 128 B line.
- If the size is known, create the table with enough buckets.

# 11. Hypothesis scorecard

<div class="cap tcap">Table 14. Predictions from <code>docs/HYPOTHESES.md</code>.</div>

| ID | Prediction (short) | Verdict | Evidence |
|---|---|---|---|
| H1 | Global mutex does not scale | Supported | 18t / 1t between 0.06 and 0.33 (all workloads, sizes) |
| H2 | Same cost at 1 thread | Supported | at most 4% apart (all) |
| H3 | Striped lookup 4x at 6t; 50 to 90% of no-lock at 18t | Refuted | N = 2^14: 3.28x; 19% |
| H4 | Lookup scales better than mixed, then update | Supported | N = 2^14, 18t: 3.17, 2.33, 1.48 |
| H5 | Throughput falls with N; speedup rises | Partly refuted | speedup yes, throughput no |
| H6 | No-lock gain under 3x; thread-count fit higher | Supported | lookup, 2^14: 2.7x; 0.274 vs 0.264 |
| H7 | Flat beyond 1024 stripes; contention as 1/stripes | Mostly refuted | 4096 vs 1024: +11% to +39% (mixed) |
| H8 | Global p99 at least 10x striped | Supported | mixed 18t, 2^14: 138x |
| H9 | Counter spacing 8, 64, 128, 256 B | Partly supported | 64 B: 2.5x only at 18t |
| H10 | Packed locks: under 10% at 1024, over 10% at 16 | Refuted in part | lookup, 18t: 15% and 17% |
| H11 | Shared size counter costs 20% | Refuted | update, 18t: 10% |
| H12 | Growth costs 25% | Supported | striped, 6t: 46% |
| H13 | Injected bugs are caught | Supported | 20 and 20 of 20 runs; TSan both |
| H14 | Node cache: faster, monotone, same at 1t | Partly supported | update, 2^14: 2t 194%, 4t 16%, 1t 24% |

# 12. Limitations

- No LLC-miss or coherence counters: the explanations in Sections 4, 5 and 7 are inferred.
- No pinning: which cores run which threads is the scheduler's choice; only the share of cycles by core type is recorded.
- Thread scaling was measured with 1024 stripes; 4096 only in the mixed workload, at 6 and 18 threads, N = 2^14 and 2^20.
- Uniform random keys only. Skewed keys would concentrate load on a few stripes.
- One lock type. Reader-writer locks, spinlocks and lock-free designs were not measured.
- Insert rounds at N = 2^14 last well under a millisecond, so thread release matters more there.
- A busy laptop with heavy swap use; one machine. Hypotheses are not committed to git.

# 13. Reproducibility

Sources in `src/`, stress test in `tests/`, scripts in `scripts/`, every run in `data/raw/`, summaries in `data/processed/`, logs and machine capture in `data/env/`. From `Project-A4/`, `scripts/run_all.sh` builds, tests, measures (about 15 minutes), analyzes and writes the PDF; `--no-measure` regenerates from the saved data. The README maps tables and figures to data.

# Appendix A. AI-use note

- **Tool.** Claude Code (model Claude Sonnet 5.5), on 11 December 2026.
- **AI.** Hash table implementation; stress and race tests; scaling, latency and false-sharing measurements; contention, coherence and Amdahl analysis; concurrency pitfalls, hypotheses, resizing results and recommendations; report text.
- **Human.** Provided the assignment, a task brief naming specific risks (resizing, fairness between strategies, padding, unequal cores, timer resolution) and the test machine; closed iPhone Mirroring before measurement.
