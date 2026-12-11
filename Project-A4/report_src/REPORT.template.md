<div class="title">A Concurrent Hash Table on an Apple M5 Max</div>
<div class="subtitle">ECSE 4320/6320 Advanced Computer Systems, Track A Project A4</div>
<div class="date">December 11, 2026</div>
<div class="date">Tiffany Cheng</div>

# Summary

A chained hash table (64-bit keys, 16-byte values) was written in C and run with one global mutex and with 1024 lock stripes. The two are the same code with a different lock count. All performance numbers come from one run of the final code on 11 December 2026 ({{run_start}} to {{run_end}}).

- **Global mutex (measured).** At 18 threads it was slower than at 1 thread in every workload and size ({{g_best}} to {{g_worst}} of the 1-thread rate).
- **Striping (measured).** Mixed 70/30, N = 2^14: {{x_mixed_s_6}} M ops/s at 6 threads and {{x_mixed_s_18}} at 18, against {{g_mixed_s_6}} and {{g_mixed_s_18}} for the global mutex. At 18 threads p99 latency was {{lat_p99_x_s}} against {{lat_p99_g_s}}.
- **Limits (measured).** With 1024 stripes, throughput fell {{drop_lo}} to {{drop_hi}} from 6 to 8 threads (lookup, mixed, update; all sizes), as threads left the six Super cores. This is not a ceiling for striping: with 4096 stripes, mixed at N = 2^20 ran at {{st_l_4096_18}} M ops/s on 18 threads against {{st_l_4096_6}} on 6. Insert-only never beat its 1-thread rate at N = 2^14 and 2^17.
- **False sharing (measured).** Per-thread fetch-add counters 8 B apart were up to {{fs8_hi}}x slower than 128 B apart. Counters 64 B apart cost almost nothing up to 6 threads but {{fs64_18}}x at 18.
- **Pitfall found (measured).** `malloc` inside the critical section dominated some write results: striped update at 2 threads, N = 2^14, ran at {{al_update_s_2_m}} M ops/s with `malloc` and {{al_update_s_2_c}} with a per-thread node cache.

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
| Host state | Not idle: iPhone Mirroring was closed before measuring, other desktop applications stayed open (no process list was saved), about {{swap_gb}} GB of swap in use; no thermal pressure in {{rows}} runs. Median interquartile range of scaling results {{iqr_med}}, worst {{iqr_max}}. {{rep_configs}} configurations were measured by more than one experiment: their medians differ by {{rep_median}} typically, by more than 3% in {{rep_over3}} cases and by up to {{rep_max}} (Section 7) |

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

**Measured:** {{plain_runs}} multithreaded runs with {{plain_resizes}} resizes and {{plain_checks}} checks passed; the same tests are clean under ThreadSanitizer ({{tsan_runs}} runs) and AddressSanitizer with UBSan ({{asan_runs}} runs). Apple's AddressSanitizer does not check for leaks. Helgrind does not run on this system.

# 3. Thread scaling

**Expectation (H1 to H4).** The global mutex is slower at 18 threads than at 1 everywhere. At 1 thread the strategies are within 10%. Striped lookup reaches at least 4x at 6 threads and 50 to 90% of the no-lock rate at 18. At 18 threads striped speedup ranks lookup, then mixed, then update.

![Figure 1. Throughput against threads (log scale). The dotted line marks 6 threads, the number of Super cores. Bands: interquartile range.](../plots/scaling.png){width=80%}

{{table:scaling}}

**Result (measured).** At 1 thread the two differ by at most {{one_thread_gap}}. The global mutex loses throughput as soon as a second thread arrives. Striped beats it at 18 threads by {{ratio18_lo}}x to {{ratio18_hi}}x. Striped lookup reaches {{sp6_lookup_s}}x, {{sp6_lookup_m}}x and {{sp6_lookup_l}}x at 6 threads for the three sizes, and at 18 threads only {{cap18_s}}, {{cap18_m}} and {{cap18_l}} of the no-lock rate. At 18 threads speedup ranks lookup ({{sp18_lookup_s}}x at N = 2^14), mixed ({{sp18_mixed_s}}x), update ({{sp18_update_s}}x), and likewise at the other sizes.

**Verdicts.** H1 and H2 **supported**. H3 **refuted**: 4x at 6 threads was reached only at N = 2^20, and the share of the no-lock rate was far below 50% at every size. H4 **supported**.

**Where striping does not help (measured).** Insert-only runs at {{x_insert_s_1}} M/s on 1 thread and at best {{ins_best_s}} on more (N = 2^14); {{x_insert_m_1}} against {{ins_best_m}} at 2^17. Only at 2^20 do threads pay: {{x_insert_l_1}} to {{ins_best_l}}. The 1-thread rate is high because its nodes were reserved in order beforehand, while with more threads each insert must fetch lock and bucket lines that another core has just written (**inferred**).

# 4. Contention and coherence

{{table:counters}}

**The global mutex is a software contention point (measured).** From 1 to 6 threads, mixed N = 2^14, cycles per operation go from {{cyc_g_1}} to {{cyc_g_6}}, kernel time reaches {{sys_g_6}} and context switches {{csw_g_6}} per 1,000 operations. Waiting threads sleep and must be woken; with 18 threads kernel time is {{sys_g_18}}. Each hand-over also moves the lock word and the data it protects to another core (**inferred**).

**Striped locking trades that for line movement (inferred).** With 1024 stripes, contention is rare ({{con_s_1024_6}} of acquisitions at 6 threads, {{con_s_1024_18}} at 18), yet cycles per operation rise from {{cyc_x_1}} to {{cyc_x_6}} at 6 threads with almost the same instruction count ({{ins_x_1}} and {{ins_x_6}}). At 18 threads the waits that remain still matter: kernel time is {{sys_x_18}}. Even a lookup writes its lock, so the lock's line, and for writes the bucket and node lines, must be fetched from whichever core wrote it last. The no-lock control, which writes nothing shared, keeps scaling.

**The step from 6 to 8 threads with 1024 stripes (measured, mechanism inferred).** Up to 6 threads all work ran on Super cores ({{super_6}}); at 8 the share is {{super_8}}. With 1024 stripes, mixed throughput drops from {{x_mixed_s_6}} to {{x_mixed_s_8}} M/s and cycles per operation rise from {{cyc_x_6}} to {{cyc_x_8}}, while no-lock lookups still gain ({{nl_s_6}} to {{nl_s_8}}). Work on Performance cores runs under another L2, so written lines must now cross between core groups, which is likely much slower than moving within one. At 18 threads each thread spent {{thread_super_lo}} to {{thread_super_hi}} of its cycles on Super cores: threads migrate, so no thread had a fixed core type.

## Stripe count

**Expectation (H7).** At 18 threads mixed throughput rises with the stripe count to about 256 and changes less than 10% from 1024 to 4096; the contended share falls roughly as 1/stripes.

![Figure 2. Mixed workload against the number of stripes.](../plots/stripes.png){width=86%}

{{table:stripes}}

**Result and verdict (measured).** Throughput kept rising: 4096 stripes beat 1024 by {{st_gain_lo}} to {{st_gain_hi}} in the four cases. From 64 stripes up the contended share falls steeply; below that it does not, because a thread that finds a global lock held goes to sleep, which lets the running thread take it again and again uncontended (**inferred**). H7 is **refuted** on throughput and holds only at high stripe counts for contention. The padded lock array grows to 512 KB at 4096 stripes without cancelling the gain; larger counts were not measured. The counting runs are slower than the throughput runs, so the shares are indicative.

**The 6-thread peak depends on the stripe count (measured).** In this experiment mixed at N = 2^14 with 1024 stripes is clearly faster on 6 threads than on 18 ({{st_s_1024_6}} against {{st_s_1024_18}} M/s). With 4096 stripes the medians reverse ({{st_s_4096_6}} against {{st_s_4096_18}}), though single runs overlap, so the safe reading is that the peak is gone. At 2^20, 18 threads are slightly ahead with 1024 stripes ({{st_l_1024_6}} to {{st_l_1024_18}}) and clearly ahead with 4096 ({{st_l_4096_6}} to {{st_l_4096_18}}). At 2^14 and 18 threads, going from 1024 to 4096 stripes cuts kernel time from {{stsys_s_1024_18}} to {{stsys_s_4096_18}}. So part of the shortfall of 18 threads at 1024 stripes is lock waiting that more stripes remove, and the move to Performance cores does not by itself rule out a gain (**inferred**). 4096 stripes were not run at 8 threads, so whether the step from 6 to 8 remains there is unknown.

# 5. Amdahl's Law and unequal cores

**Expectation (H5, H6).** Striped throughput falls as N grows, and its speedup at 18 threads is higher at 2^20 than at 2^14. The no-lock control gains less than 3x from 6 to 18 threads, so fitting against thread count overstates the serial fraction.

Amdahl's Law S = 1/(s + (1 - s)/p) assumes p equal processors. Here the added 12 are a different core type, so p is replaced by the measured capacity C(p) of the no-lock control: C(18) is {{c18_lo}} to {{c18_hi}}.

![Figure 3. Speedup with 1024 stripes, the capacity curve, and Amdahl fits made on 1 to 6 threads only and extrapolated.](../plots/speedup.png){width=86%}

{{table:amdahl}}

**Result (measured; all striped fits use 1024 stripes).** From 6 to 18 threads the no-lock control gains {{nolock_gain_s}}x, {{nolock_gain_m}}x and {{nolock_gain_l}}x. A fit made on the Super cores overpredicts the 18-thread speedup by {{over_lo}} to {{over_hi}}. For the global mutex the fitted s is {{gs_lo}} to {{gs_hi}}, above 1.

**Interpretation.** s is not the size of a serial section of code here. It is one fitted number that lumps together lock waits, sleeps and wake-ups, and line movement (**inferred**). That is also why one value cannot cover both sides of the step at 8 threads seen with 1024 stripes. A value above 1 means Amdahl's Law cannot describe the global mutex at all: it predicts that extra threads never hurt. Capacity-based and thread-count fits differ little ({{s_capacity_lookup_s}} against {{s_threads_lookup_s}} for lookup at 2^14) because the striped table is far below either limit.

**Why s is smaller for larger tables (inferred).** One thread runs mixed operations at {{x_mixed_s_1}} M/s at N = 2^14 and {{x_mixed_l_1}} at 2^20: in the larger table, more of each operation is spent waiting for buckets and nodes to arrive from memory. Different threads can wait for memory at the same time, so this added time scales. The chance of finding a lock held does not grow with it ({{con_s_1024_18}} and {{con_l_1024_18}} at 18 threads). The costs of sharing are therefore a smaller part of each operation, and the fitted s falls from {{s_capacity_mixed_s}} to {{s_capacity_mixed_l}} (mixed, all points).

**Verdicts.** H5 **partly refuted**: speedup is higher at 2^20, but throughput does not fall steadily with N (mixed at 18 threads: {{x_mixed_s_18}}, {{x_mixed_m_18}}, {{x_mixed_l_18}}). H6 **supported**, with the small practical difference just noted.

# 6. Tail latency

**Expectation (H8).** At 18 threads, mixed, the global p99 is at least 10x the striped p99.

![Figure 4. Median and p99 latency, mixed workload (log scale).](../plots/latency.png){width=86%}

{{table:latency}}

**Result (measured).** H8 **supported**: the p99 ratio is {{p99_ratio_s}}x, {{p99_ratio_m}}x and {{p99_ratio_l}}x for the three sizes. The global **median** stays at one or two ticks and is not worse than striped: a thread that holds a free mutex proceeds quickly while the others sleep. Only the tail shows the wait, so a median alone would be misleading. Striped p99.9 still reaches {{lat_p999_x_s}} at 18 threads, long enough to be a sleep or preemption (**inferred**).

# 7. False sharing

**Expectation (H9).** With 2 or more threads, counters 8 B apart are at least 5x slower than 128 B apart, 64 B apart still at least 2x slower, and 128 and 256 B within 10%.

![Figure 5. Time per increment of per-thread counters.](../plots/false_sharing.png){width=86%}

{{table:fs}}

**Result (measured).** With fetch-add, 8 B spacing costs {{fs8_lo}}x to {{fs8_hi}}x. 64 B spacing is within {{fs64_small}} of 128 B up to 6 threads, then {{fs64_12}}x slower at 12 and {{fs64_18}}x at 18. 256 B matches 128 B within {{fs256_dev}}.

**Interpretation.** The data fit a 64 B unit of conflict inside one L2 group and a 128 B unit between groups (**inferred**). Padding to 128 B, the reported line size, is therefore right, while a test run on 6 threads would have concluded that 64 B is enough. A second trap: with a relaxed load followed by a store instead of fetch-add, 8 B spacing costs only {{fs_plain_8_18}}x at 18 threads, so a counter test written that way would hardly show false sharing at all. H9 is **partly supported**: right at 8 and 256 B, right for 64 B only across groups.

## In the table: lock array and size counter

**Expectation (H10, H11).** Packing the locks changes throughput less than 10% with 1024 stripes and costs at least 10% with 16 stripes at 18 threads. One shared atomic size counter costs striped update at least 20% at 18 threads.

{{table:padding}}

{{table:sizecount}}

**Result and verdicts (measured).** Packing cost {{pad_lookup_1024_6}} (6 threads) and {{pad_lookup_1024_18}} (18) in lookup with 1024 stripes, {{pad_mixed_1024_18}} in mixed at 18; with 16 stripes at 18 threads {{pad_lookup_16_18}} in lookup and {{pad_mixed_16_18}} in mixed. H10 is **refuted** for 1024 stripes; for 16 stripes it holds in lookup and not in mixed. The packed layout ({{pad_stride}} B apart) both shares lines between neighbouring locks and makes some mutexes straddle two lines; this experiment cannot separate the two (**inferred**). 

**Size counter (measured).** In update at 18 threads the shared counter was {{sc_update_18}} slower: all its runs ({{sc18_sh_lo}} to {{sc18_sh_hi}} M/s) were below all runs with a count per stripe ({{sc18_own_lo}} to {{sc18_own_hi}}), and three experiments agree on that baseline within {{rep18_max}}. At 6 threads the difference of {{sc_update_6}} is **not established**. The same baseline (update, N = 2^14, 1024 stripes, 6 threads) measured {{rep6_scaling}}, {{rep6_sizecount}} and {{rep6_alloc}} M/s in the scaling, size-counter and allocator experiments, a spread of {{rep_max}}, and single runs of the two designs overlap. In mixed at 18 threads the cost was {{sc_mixed_18}}. A shared line that every writer updates would explain a cost (**inferred**), but it is modest here, and H11's 20% is **refuted**.

# 8. Pitfalls

## 8.1 Choosing the bucket before taking the lock

A natural way to write `insert` is to compute `&buckets[h % nbuckets]` and then lock the stripe. It is correct until the table can resize: another thread may replace the array in between, and the insert writes into freed memory or the wrong chain. The mistake is easy to miss in review and in any test that never resizes. It and an unprotected size counter were built as variants.

{{table:bugs}}

**Measured.** H13 **supported**: ThreadSanitizer reported both on its first run, and without it the stale bucket crashed {{bug_stale_bucket_crash}} and failed checks in {{bug_stale_bucket_fail}} of {{bug_runs}} runs; the size race failed checks in {{bug_size_race_fail}}. The rule that prevents the first is I5.

## 8.2 The allocator inside the critical section (found in this work)

The first version called `malloc` for each new node while holding the lock. Striped update then ran slower on 2 threads than on 1. Call-stack samples of that case (`data/env/sample_*`) showed time in libmalloc's own lock and free lists: the table was striped but the allocator was shared. H14 was written before the node cache.

{{table:alloc}}

**Measured.** With 1024 stripes, update, N = 2^14, the cache gains {{al_update_s_2_gain}} at 2 threads and {{al_update_s_4_gain}} at 4; instructions per operation at 2 threads fall from {{al_instr_m}} to {{al_instr_c}}. With the cache, update and mixed rise at every step from 1 to 6 threads. At 1 thread the cache is {{al_update_s_1_gain}} faster in update. H14a is **supported at 2 threads only**, H14b **supported**, H14c **refuted**.

## 8.3 A benchmark that oversubscribed itself (found in this work)

In an earlier insert harness the main thread spun while 18 workers ran, 19 runnable threads on 18 cores. Short rounds waited for a time slice, and N = 2^14 on 18 threads read several times lower than with the fix. It looked like a scalability collapse of the table. The main thread now sleeps and the suite was rerun; the discarded data is in `data/raw/superseded/`.

# 9. Resizing under concurrency

**Expectation (H12).** Filling with resizing (striped, 6 threads) is at least 25% slower than filling a fixed table.

{{table:growth}}

**Measured.** The growing table made {{grow_resizes}} resizes to {{grow_buckets}} buckets with both strategies and was {{grow_1024_6}} slower than a fixed table of that size (striped, 6 threads): H12 **supported**. The fixed-table runs at 6 threads vary widely (interquartile range {{grow_fixed_q1}} to {{grow_fixed_q3}} M/s), but the growing table is at least {{grow_floor}} slower even against the lower quartile. A resize takes every lock and rehashes on one thread, so all other threads stop. That serial part is larger in relative terms for the striped table ({{grow_1024_18}} slower at 18 threads) than for the global one ({{grow_1_18}}), which was already serial.

# 10. Recommendations

These cover only what was measured: this machine, uniform keys, 16-byte values.

- If 2 or more threads share the table, use striping, not one mutex. At 1 thread they cost the same.
- To fill a table (insert only) at N = 2^14 or 2^17, use one thread: {{x_insert_s_1}} and {{x_insert_m_1}} M inserts/s with 1024 stripes, against at best {{ins_best_s}} and {{ins_best_m}} with more. At 2^20 threads helped: {{x_insert_l_6}} on 6 against {{x_insert_l_1}} on 1. Measured with a pre-sized table and nodes reserved before timing.
- For the mixed workload, 4096 stripes were faster than 1024 at 6 and 18 threads.
- With 1024 stripes, mixed and update at N = 2^14 and 2^17 ran fastest on 6 of the thread counts tried. With 4096 stripes that advantage was gone in mixed at 2^14, and at 2^20 18 threads were clearly faster than 6, so choose the stripe count and thread count together, by measurement.
- Keep `malloc` out of the critical section, here with a per-thread node cache.
- Put each lock on its own 128 B line.
- If the size is known, create the table with enough buckets.

# 11. Hypothesis scorecard

<div class="cap tcap">Table 14. Predictions from <code>docs/HYPOTHESES.md</code>.</div>

| ID | Prediction (short) | Verdict | Evidence |
|---|---|---|---|
| H1 | Global mutex does not scale | Supported | 18t / 1t between {{g_best}} and {{g_worst}} (all workloads, sizes) |
| H2 | Same cost at 1 thread | Supported | at most {{one_thread_gap}} apart (all) |
| H3 | Striped lookup 4x at 6t; 50 to 90% of no-lock at 18t | Refuted | N = 2^14: {{sp6_lookup_s}}x; {{cap18_s}} |
| H4 | Lookup scales better than mixed, then update | Supported | N = 2^14, 18t: {{sp18_lookup_s}}, {{sp18_mixed_s}}, {{sp18_update_s}} |
| H5 | Throughput falls with N; speedup rises | Partly refuted | speedup yes, throughput no |
| H6 | No-lock gain under 3x; thread-count fit higher | Supported | lookup, 2^14: {{nolock_gain_s}}x; {{s_threads_lookup_s}} vs {{s_capacity_lookup_s}} |
| H7 | Flat beyond 1024 stripes; contention as 1/stripes | Mostly refuted | 4096 vs 1024: +{{st_gain_lo}} to +{{st_gain_hi}} (mixed) |
| H8 | Global p99 at least 10x striped | Supported | mixed 18t, 2^14: {{p99_ratio_s}}x |
| H9 | Counter spacing 8, 64, 128, 256 B | Partly supported | 64 B: {{fs64_18}}x only at 18t |
| H10 | Packed locks: under 10% at 1024, over 10% at 16 | Refuted in part | lookup, 18t: {{pad_lookup_1024_18}} and {{pad_lookup_16_18}} |
| H11 | Shared size counter costs 20% | Refuted | update, 18t: {{sc_update_18}} |
| H12 | Growth costs 25% | Supported | striped, 6t: {{grow_1024_6}} |
| H13 | Injected bugs are caught | Supported | {{bug_stale_bucket_caught}} and {{bug_size_race_caught}} of {{bug_runs}} runs; TSan both |
| H14 | Node cache: faster, monotone, same at 1t | Partly supported | update, 2^14: 2t {{al_update_s_2_gain}}, 4t {{al_update_s_4_gain}}, 1t {{al_update_s_1_gain}} |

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
