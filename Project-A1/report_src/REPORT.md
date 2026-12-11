<div class="title">Cache/TLB Behavior, QoS Scheduling and Their Interaction on an Apple M5 Max</div>
<div class="subtitle">ECSE 4320/6320 Advanced Computer Systems, Track A Project A1</div>
<div class="date">December 11, 2026</div>
<div class="date">[TODO (student): author name or names]</div>

# Summary

Two mechanisms are studied on one machine: **cache, TLB and prefetcher behavior** (Mechanism 1) and **scheduling and isolation through thread QoS classes and `taskpolicy`** (Mechanism 2), plus the **interaction** between where a thread is scheduled and how large its working set is. All results come from runs on 11 December 2026 unless a table says otherwise.

- **Memory hierarchy (measured).** A dependent load on a Super core costs 0.656 ns up to 128 KB, then 2.62 ns, 7.11 to 8.12 ns, and 109 ns in DRAM. Spreading lines over 16 KB pages adds 7.2 ns (random in-page offsets) or 13.4 ns (regular offsets) at 65,536 pages.
- **Scheduling (measured).** On an idle machine the five thread QoS classes differ by 0.5% for one thread. `taskpolicy -b` slows the same loop 3.22x, almost exactly the clock ratio of 3.16 (4.57 to 1.45 GHz) at unchanged cycles per operation. Under contention, thread QoS class does not isolate: CPU share stays at 0.47 to 0.48 for every class.
- **Interaction (measured).** Moving a thread from a Super to a Performance core at full clock changes load latency by anywhere from 0.66x (1.4 MB) to 6.6x (128 KB), depending only on working-set size. Inside both L1 caches and in DRAM the change is under 10%.
- **Pitfall corrected.** A sequentially linked pointer chase reports 7.97 ns at 1 GB, 13.6 times too low, while passing every functional check.
- **Failure case.** A 36-thread memory-bound run measured the memory compressor, not the scheduler. The per-thread instruction counter exposed it.

Statements are marked as **measured** (read from saved data), **inferred** (a mechanism that fits the data but was not observed directly) or **hypothesis** (a prediction or an untested explanation).

# 1. Setup and method

<div class="cap tcap">Table 1. Hardware, software and run conditions (captured in <code>data/env/</code> before and after the run).</div>

| Item | Value |
|---|---|
| Machine | MacBook Pro (Mac17,6), Apple M5 Max, 36 GB unified memory |
| Cores | 6 "Super" (L1D 128 KB, L2 16 MB shared by 6) and 12 "Performance" (L1D 64 KB, L2 8 MB shared by 6) |
| Lines, pages, timer | 128 B cache lines, 16 KB pages, 24 MHz timebase (41 ns step, 6.7 ns per call) |
| SMT | None: 18 physical and 18 logical CPUs |
| OS | macOS 27.0.1 (build 26A434, Darwin 27.0.0), bare metal, no virtual machine |
| Compiler and flags | Apple clang 21.0.0; `-O2 -std=c17 -Wall -Wextra -mcpu=native -pthread` |
| Analysis | Python 3.13.15, numpy 2.5.4, matplotlib 3.11.2 |
| Power and frequency | AC power, `powermode 0`; macOS exposes no governor or fixed frequency; clock is measured per repetition |
| Pinning | Not available. QoS and `taskpolicy` are scheduling hints; placement is observed, never set |
| Repetitions | 3 shuffled rounds of 5 (15 per point; the sequential-chase "before" data uses 10), after warm-ups |
| Host state | Not an idle machine: desktop applications and the AI coding session stayed open; 1-minute load 2.2 at the start of the full run; no thermal warning recorded. The stride control ran later the same night |

<div class="cap tcap">Table 2. Linux facilities named in the assignment and what replaces them here.</div>

| Linux facility | Used instead | Limitation |
|---|---|---|
| `perf stat` | `thread_selfcounts` (per-thread instructions, cycles and CPU time per core type); Instruments `xctrace` as a cross-check | Private, undocumented interface. No cache-miss or TLB-miss events |
| `taskset`, `chrt`, `nice` | Thread QoS classes and `taskpolicy` | Hints only; this is not pinning |
| cgroups | None | No CPU or memory limits were imposed |
| `numactl` | Not applicable | One package with unified memory |
| hugetlbfs, THP | Not used | Only the 16 KB base page was measured |
| SMT and governor controls | Not applicable | No SMT; no user-settable governor |

**Timing and noise control.** Time is `mach_absolute_time` converted to ns; the timed regions of the chase and bandwidth benchmarks are at least 20 ms. A fixed-work loop has an interquartile range of 3.4% of its median. Configurations run in a new random order each round under `caffeinate`. Power and thermal state are recorded around every invocation, and a disturbed repetition is flagged and excluded (0 of 27,708 rows). Repetitions with page faults inside the timed region are also excluded. Tables report medians; plot bands are interquartile ranges.

**Correctness and sanity checks** (all passed from a clean build, `data/diagnostics/test_harness.log`, 25 checks):

- Every pointer chase is verified to be one cycle visiting every node, and a deliberately broken chain is rejected.
- Sequential-order and random-order read kernels must give the same checksum as a scalar XOR; the triad has a known answer.
- The counter interface is accepted only after known answers: a dependent add chain costs 1.001 cycles per add (expected 1), and a chase step is 3.001 instructions (expected 3) and 3.059 cycles in L1.
- The timed chase loop was checked in the disassembly: `ldr x25, [x25]; subs; b.ne`, each load depending on the previous one.
- Placement from the counters agrees with Instruments: share of CPU time on Super cores is 0.995 to 1.000 for a plain thread, 0.993 to 1.000 for a single background-QoS thread (two probes each), 0.000 under `taskpolicy -b`, and 0.266 for four background-QoS threads (counter mean in separate runs: 0.33).

# 2. Mechanism 1: caches, TLB and prefetcher

| | |
|---|---|
| **Question** | How do load latency and read bandwidth depend on working-set size and access order, and where are the cache and TLB boundaries? |
| **Hypotheses** | H1a: L1 up to 128 KB at 1.2 ns or less, L2 at 3 to 6 ns up to 16 MB, a system-level cache step at 10 to 30 ns, DRAM at 80 to 130 ns. H1b, H5: translation penalty from 256 to 1024 pages; 4 to 12 ns at 65,536 pages with random in-page offsets. H1c, H6: sequential reads at least 3x random-line reads in DRAM, 1.5x to 3x in L2 |
| **Design** | Pointer chase over a random single-cycle permutation (Sattolo), one node per 128 B line, 4 KB to 2 GB. TLB test: the same number of lines either packed or one per page. Bandwidth: NEON kernels that read every byte of each line once, in sequential or random line order, and a STREAM-style triad |
| **Controlled** | One thread, default QoS (observed on a Super core in every repetition), same binary and seed, buffers touched before timing |
| **Metrics** | ns and core cycles per load; GB/s and bytes per cycle; page faults in the timed region |
| **Expected failure** | A predictable chase lets the prefetcher hide latency (Section 5); a kernel limited by its own arithmetic hides the memory system; first-touch faults inflate timings |

## 2.1 Latency against working set

![Figure 1. Latency per dependent load against working-set size. The sequential chain is the flawed design discussed in Section 5.](../plots/mech1_latency_naive_vs_random.png){width=88%}

<div class="cap tcap">Table 3. Random single-cycle pointer chase on a Super core (median of up to 15 repetitions; cycles from the per-thread counter).</div>

| Working set | Latency (ns) | Core cycles | Sequential chase (ns) | Reading |
|---|---|---|---|---|
| 32 KB | 0.655 | 3.01 | 0.655 | L1D |
| 512 KB | 2.62 | 12 | 1.2 | first L2 step |
| 4 MB | 7.61 | 34.9 | 1.82 | second L2 step |
| 16 MB | 22.7 | 104 | 2.43 | past L2 |
| 32 MB | 47 | 216 | 4.15 | ramp, no flat step |
| 1 GB | 109 | 499 | 7.97 | DRAM |

**Result (measured).** Latency is flat at 3 cycles up to 128 KB, matching the Super core's reported L1D. There are then two steps below the 16 MB L2 size: 12 cycles from about 180 KB to 1 MB, and 33 to 37 cycles from 1.5 MB to 8 MB. Past 16 MB latency ramps without a flat step until about 100 MB, then stays near 109 ns to 2 GB.

**Interpretation.** H1a is **partly supported**: the L1 edge and DRAM level are as predicted, the L2 level is not one plateau at 3 to 6 ns, and no separate system-level cache step can be read from the curve. The two L2 steps could be a nearer and a farther part of the shared L2 (**hypothesis**; no miss counters are available). The system-level cache size is therefore not reported.

## 2.2 TLB reach

![Figure 2. The same number of cache lines, packed or one per 16 KB page.](../plots/mech1_tlb.png){width=100%}

<div class="cap tcap">Table 4. Same number of lines, packed or one per 16 KB page (ns per load).</div>

| Lines (= pages) | Pages span | Packed | Paged, random offset | Paged, regular offset | Random minus packed | Regular minus packed |
|---|---|---|---|---|---|---|
| 128 | 2 MB | 0.654 | 0.656 | 0.654 | 0.0 | -0.0 |
| 256 | 4 MB | 0.655 | 1.96 | 1.96 | 1.3 | 1.3 |
| 1,024 | 16 MB | 0.661 | 3.04 | 1.97 | 2.4 | 1.3 |
| 2,048 | 32 MB | 2.57 | 3.96 | 6.92 | 1.4 | 4.4 |
| 4,096 | 64 MB | 2.61 | 7.97 | 12.1 | 5.4 | 9.5 |
| 8,192 | 128 MB | 2.72 | 10.9 | 12.6 | 8.2 | 9.8 |
| 65,536 | 1 GB | 8.11 | 15.3 | 21.5 | 7.2 | 13.4 |

**Result (measured).** The paged layouts first cost more at 256 pages (1.3 ns over packed). A second rise starts between 2,048 and 4,096 pages. At 65,536 pages the random-offset layout adds 7.2 ns and the regular-offset layout 13.4 ns (the 6 October session measured 18.5 ns with the regular layout).

**Interpretation.** The two rises fit a first-level and a second-level TLB (**inferred**). The two paged layouts use the same number of lines and pages, yet their cost differs, so "paged minus packed" is not a pure translation cost. The cause of the difference is not known. It is not an uneven spread over in-page line positions: the regular layout puts exactly the same number of lines at each of the 128 positions, and random offsets do not. Physical addresses, which can decide placement in larger caches, are not visible. H5, which defined the penalty with random offsets, is **supported** as a measurement. H1b is **partly supported**: onset as predicted; its "at least 10 ns" is met with regular offsets and not with random ones.

## 2.3 Bandwidth and the prefetcher

![Figure 3. Single-thread bandwidth. Both read kernels move the same bytes and differ only in line order.](../plots/mech1_bandwidth.png){width=84%}

<div class="cap tcap">Table 5. Single-thread bandwidth (GB/s, median).</div>

| Working set | Read, sequential lines | Read, random lines | Seq / random | Triad |
|---|---|---|---|---|
| 32 KB | 211 | 208 | 1.0x | 266 |
| 512 KB | 143 | 111 | 1.3x | 138 |
| 8 MB | 123 | 73.2 | 1.7x | 130 |
| 64 MB | 104 | 14.4 | 7.2x | 131 |
| 1 GB | 95.4 | 7.82 | 12.2x | 132 |

**Result (measured).** In L1 both orders reach about 211 GB/s (47.4 bytes per cycle). At 8 MB sequential order is 1.7x faster; at 1 GB it is 12.2x faster (95.4 against 7.82 GB/s). The triad holds 132 GB/s in DRAM, 38% above the sequential read.

**Interpretation.** Bandwidth times unloaded latency estimates the lines in flight: about 7 for random order and 81 for sequential order (**inferred**, since loaded latency was not measured). Random order depends on the out-of-order window to overlap independent misses; sequential order also lets the prefetcher request lines ahead of the program. H6a to H6c are **supported**. H1c is **partly supported**: its L2 ratio and its 30% triad agreement both failed. That the triad's two independent read streams sustain more outstanding lines than one is an untested **hypothesis**.

# 3. Mechanism 2: scheduling and isolation through QoS

| | |
|---|---|
| **Question** | What do thread QoS classes and `taskpolicy` change in throughput, tail latency, CPU share, core type and clock, alone, with many threads, and under competing load? |
| **Hypotheses** | H2a, H4a: idle, thread QoS changes under 3% and runs on Super. H2b, H4b: background process policy is 2.5x to 4x slower, on Performance cores at 1.0 to 1.8 GHz, mostly a clock effect. H2c, H4c: 36 threads halve CPU share; 4 or more background-QoS threads leave the Super cores. H2d, H4d: under a hog, thread QoS does not change CPU share. H2e: background policy is starved |
| **Design** | Fixed work in 200 chunks: a compute loop (1 M dependent multiply-adds per chunk) or a DRAM chase (8,000 loads per chunk, 256 MB per thread). Competing load is a separate process with 36 user-interactive spinning threads |
| **Controlled** | Same binary; QoS set inside each worker and read back; start barrier; one warm-up pass |
| **Metrics** | Work per second, CPU time over wall time, p99 chunk time, per-thread cycles, instructions, core type and clock |
| **Expected failure** | A hint may be ignored; starved runs take minutes; applying QoS to the wrong thread produces plausible output |

## 3.1 One thread on an idle machine

<div class="cap tcap">Table 6. One thread, idle machine (medians of 15 repetitions). Share, clock and cycles are for the compute loop.</div>

| Setting | Compute (M multiply-adds/s) | DRAM chase (M loads/s) | Share of cycles on Super | Clock (GHz) | Cycles per multiply-add |
|---|---|---|---|---|---|
| Thread QoS interactive | 1145 | 9.39 | 1.00 | 4.59 | 4.00 |
| Thread QoS default | 1142 | 9.38 | 1.00 | 4.57 | 4.00 |
| Thread QoS background | 1140 | 9.39 | 1.00 | 4.58 | 4.00 |
| taskpolicy -c utility | 1132 | 9.39 | 1.00 | 4.58 | 4.01 |
| taskpolicy -c background | 343.6 | 2.88 | 0.00 | 1.40 | 4.02 |
| taskpolicy -b | 355.3 | 2.87 | 0.00 | 1.45 | 4.02 |

**Result (measured).** Thread QoS classes are within 0.5% of each other, all on Super cores near 4.6 GHz. Both background process policies run entirely on Performance cores at about 1.4 GHz: compute is 3.22 to 3.32 times slower and the DRAM chase 3.27 to 3.26 times slower. Cycles per multiply-add barely change (4.00 against 4.02).

**Interpretation.** For this loop the slowdown is almost entirely clock: 3.22x against a clock ratio of 3.16. The policy acts as a frequency and placement limit, not a time-share limit, since CPU time stays close to wall time. H2a, H4a and H4b are **supported**. H2b is **partly supported**: the slowdowns are in range, but one background case has an interquartile range of 13% of its median against a predicted maximum of 10%.

## 3.2 Many threads

![Figure 4. Per-thread throughput and p99 chunk time against thread count. The 36-thread memory-bound points are invalid (Section 6).](../plots/mech2_threads.png){width=94%}

<div class="cap tcap">Table 7. Compute loop with N threads at thread QoS default (D) or background (B). Per-thread throughput in M/s; busy = N times CPU time over wall time; p99 in ms. Throughput, busy and p99 are medians; Super share and clock are means because some background runs are bimodal.</div>

| N | D M/s | D busy cores | D Super share | D GHz | D p99 | B M/s | B busy cores | B Super share | B GHz | B p99 |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 1142 | 1.0 | 1.00 | 4.50 | 0.9 | 1140 | 1.0 | 1.00 | 4.49 | 0.9 |
| 4 | 1070 | 4.0 | 1.00 | 4.28 | 0.9 | 352 | 3.9 | 0.33 | 2.31 | 3.3 |
| 6 | 1057 | 6.0 | 1.00 | 4.23 | 1.0 | 323.3 | 5.7 | 0.23 | 1.99 | 4.3 |
| 12 | 1065 | 12.0 | 0.49 | 4.27 | 1.0 | 151.9 | 5.3 | 0.15 | 1.77 | 9.4 |
| 18 | 1051 | 17.7 | 0.34 | 4.28 | 1.2 | 99.07 | 5.1 | 0.13 | 1.93 | 15.4 |
| 36 | 533.5 | 18.0 | 0.34 | 4.28 | 19.4 | 46.89 | 4.9 | 0.11 | 1.64 | 37.8 |

**Result (measured).** At default QoS, 4 to 18 threads lose 6.4 to 8.0% per thread while cycles per operation stay at 4.0 and the clock drops from about 4.57 GHz to between 4.23 and 4.28 GHz. At 36 threads each gets half a core and p99 rises 21x. With four or more threads, QoS `background` moves most work off the Super cores and lowers the clock. From 6 threads up, the background threads together occupy only 4.9 to 5.7 cores, however many are started.

**Interpretation.** The loss up to 18 threads is a multi-core clock reduction, not scheduling overhead (**inferred** from unchanged cycles per operation). The ceiling near 6 cores suggests background threads are confined to about one cluster (**hypothesis**). A single background thread stays on a Super core, by both the counters and Instruments (Section 1); why four do not is not explained by these data. H4c is **supported**. H2c is **partly supported**: the prediction of no more than 5% loss up to 6 threads failed.

## 3.3 Under competing load

<div class="cap tcap">Table 8. One worker against a 36-thread user-interactive hog in another process. CPU = CPU time over wall time; rate in M units/s; p99 chunk time in ms. The two taskpolicy rows use 10 or 20 chunks instead of 200, so their p99 is effectively the maximum.</div>

| Worker setting | Compute CPU | Compute rate | Compute p99 | DRAM CPU | DRAM rate | DRAM p99 |
|---|---|---|---|---|---|---|
| Thread QoS interactive | 0.474 | 505 | 19 | 0.481 | 3.82 | 20 |
| Thread QoS default | 0.471 | 504 | 19 | 0.481 | 3.81 | 21 |
| Thread QoS utility | 0.480 | 513 | 20 | 0.475 | 3.78 | 21 |
| Thread QoS background | 0.483 | 515 | 20 | 0.479 | 3.77 | 21 |
| Control: QoS background set on main thread only | 0.479 | 512 | 21 | 0.487 | 3.84 | 21 |
| taskpolicy -c background | 0.015 | 15.8 | 430 | 0.012 | 0.067 | 565 |
| taskpolicy -b | 0.009 | 8.87 | 387 | 0.011 | 0.043 | 680 |

**Result (measured).** Every thread QoS class gets 0.47 to 0.48 of a CPU with p99 near 20 ms (default and background differ by 0.011). Background process policy gets 0.85% of a CPU, and its p99 chunk time is 387 ms, 414 times the idle value. When it does run, it is on a Performance core at 4.29 GHz, not at the idle policy's 1.45 GHz.

**Interpretation.** A thread QoS class did not protect or restrain a command-line worker here. The process policy does restrain it, by starving it, which isolates the foreground load and nothing else. That clock is shared by a cluster busy with other threads would explain the 4.29 GHz (**hypothesis**). H2d, H2e and H4d are **supported**.

![Figure 5. Share of cycles on Super cores and effective clock for the compute loop, from the per-thread counters.](../plots/mech2_placement_clock.png){width=90%}

# 4. Interaction: scheduling placement and working-set size

The first session compared a plain thread with one under `taskpolicy -c background`. That changes core type and clock together, so it cannot say which caused the difference. The second design separates them. A repetition is kept only if the counters show it ran on the intended core type (16 latency repetitions were rejected; every point keeps at least 10).

| Condition | How it is obtained | Observed |
|---|---|---|
| **S** | Plain thread | Super core, 4.59 GHz |
| **H** | Thread QoS `utility`, while another process runs 6 user-interactive spinners | Performance core, 4.38 GHz |
| **B** | `taskpolicy -c background` | Performance core, 1.40 GHz |

**Hypotheses.** H7a: up to 32 KB, cycles agree within 25% and B/S in time matches the clock ratio. H7b: H/S in time is at least 3 somewhere in 96 to 128 KB and somewhere in 8 to 12 MB. H7c: in DRAM, H/S is at most 1.3 and B/S at least 2.5. **Expected failure:** the scheduler moves the thread back to a Super core, or the spinners disturb the Performance clock or shared cache. A control running QoS `utility` without spinners stays on Super cores and differs from S by 0.4% (median over sizes).

![Figure 6. Load latency by condition, in time (top) and in core cycles (bottom), with ratios to S on the right.](../plots/inter_latency_tier.png){width=96%}

<div class="cap tcap">Table 9. Latency by placement (ns per load) and ratios to the Super core.</div>

| Working set | S ns | H ns | B ns | H/S time | B/S time | H/S cycles | B/S cycles |
|---|---|---|---|---|---|---|---|
| 32 KB | 0.665 | 0.686 | 2.27 | 1.03x | 3.4x | 1.00x | 1.01x |
| 128 KB | 0.66 | 4.36 | 15.7 | 6.61x | 23.8x | 6.30x | 7.15x |
| 512 KB | 2.62 | 4.69 | 15.9 | 1.79x | 6.1x | 1.71x | 1.90x |
| 4 MB | 7.64 | 5.43 | 21 | 0.71x | 2.7x | 0.68x | 0.82x |
| 8 MB | 8.1 | 12.4 | 77.6 | 1.54x | 9.6x | 1.46x | 2.93x |
| 11 MB | 9.96 | 36.7 | 113 | 3.68x | 11.3x | 3.53x | 3.56x |
| 32 MB | 47.6 | 63.6 | 314 | 1.34x | 6.6x | 1.27x | 2.01x |
| 1 GB | 108 | 112 | 357 | 1.04x | 3.3x | 0.99x | 0.98x |

**Result (measured).**

- **Inside both L1 caches** the three conditions take the same cycles (within 0.7%). H/S in time is at most 1.05; B/S is 3.44, against a clock ratio of 3.41.
- **At 128 KB**, which fits the Super L1D (128 KB) but not the Performance L1D (64 KB), H/S is 6.61.
- **From about 1.4 to 6 MB** the Performance core is *faster* (H/S down to 0.66): its L2 hit takes about 23.8 cycles, against 34.9 on the Super core's second step. This was not predicted.
- **At 11 MB**, past the Performance L2 but inside the Super L2, H/S is 3.68.
- **In DRAM** H/S is at most 1.06, while B/S stays at 3.25 to 3.40.

**Interpretation.** The effect of the scheduling decision is set by the working set: placement alone is nearly free for L1-resident and DRAM-resident data, costs up to 6.6x where the data fits one core type's cache and not the other's, and helps slightly in a middle range. H7a to H7c are **supported**. The original, confounded prediction H3 (smallest ratio in L1, peak between 8 and 16 MB) is **partly supported**: the 8 to 16 MB peak exists, the larger peak at the L1 boundary was not predicted, and the L1 ratio is not the smallest.

In cycles, the low-power policy B is within about 20% of H outside roughly 6 to 50 MB (inside that range it needs up to twice as many), so most of its extra time is the lower clock. Its DRAM latency also takes about the same number of core cycles as H (487 against 492), so in time it is 357 ns against 112 ns. A DRAM access whose cost did not depend on the policy would have taken fewer cycles at the lower clock. The policy therefore appears to slow something outside the core as well (**hypothesis**: a slower memory fabric or lower request priority; neither can be observed without root).

![Figure 7. Read bandwidth by condition for both line orders.](../plots/inter_bandwidth_tier.png){width=100%}

<div class="cap tcap">Table 10. Single-thread read bandwidth by placement (GB/s).</div>

| Line order, working set | S | H | B | H/S | B/S |
|---|---|---|---|---|---|
| Sequential, 32 KB | 212 | 138 | 41.9 | 0.65x | 0.20x |
| Sequential, 8 MB | 123 | 111 | 32.4 | 0.90x | 0.26x |
| Sequential, 1 GB | 93.9 | 84.3 | 31.7 | 0.90x | 0.34x |
| Random, 32 KB | 206 | 138 | 41.7 | 0.67x | 0.20x |
| Random, 8 MB | 72.9 | 52.5 | 10.4 | 0.72x | 0.14x |
| Random, 1 GB | 7.89 | 4.94 | 1.58 | 0.63x | 0.20x |

**Bandwidth (measured).** At full clock the Performance core delivers 0.65 of the Super core's L1 bandwidth but 0.90 of its sequential DRAM bandwidth. Random-order DRAM reads fall to 0.63, although single-load latency is equal there, which fits fewer misses in flight on the Performance core (**inferred**).

![Figure 8. Eighteen plain threads, one buffer each, coloured by the core type each repetition actually ran on.](../plots/inter_18threads.png){width=82%}

**All cores busy (measured).** With 18 plain threads the two core types separate at 128 KB per thread (Super 0.716 ns, Performance 4.7 ns). Above a few MB per thread most repetitions migrate between core types, and from 12 MB all are near 108 ns. Six threads share each L2, so per-thread capacity runs out far below the single-thread sizes (**inferred**). The round-1 prediction of two separate groups at 8 to 16 MB was wrong.

# 5. AI-resilience checkpoint: a plausible but flawed benchmark

**The design.** Link node *i* to node *i+1*, chase the pointers and divide time by the number of loads. It is the obvious way to write a latency benchmark: each load depends on the previous one, the compiler cannot remove it, the chain passes the single-cycle check, and results are very repeatable. It was run on purpose, with its outcome predicted in advance, before the corrected version.

**What it reports (measured).** 7.97 ns at 1 GB, against 109 ns for the random chain (Figure 1). Even at 16 MB it reads 2.43 ns against 22.7 ns.

**Diagnosis.** The disassembly shows the same dependent `ldr` loop for both layouts, so the compiler is not the cause. Only the data differ. In a stride sweep over a 1 GB buffer, the time per load at 128, 256 and 512 B spacing doubles with the spacing, a constant 16.4 to 16.7 GB/s of address range, as a prefetched stream would. The expected fix is a larger stride. A larger stride also touches fewer lines (2 MB of lines at 64 KB spacing), so each spacing is compared with a random chain over exactly the same nodes (Table 11, Figure 9).

<div class="cap tcap">Table 11. Both visiting orders over the same nodes in a 1 GB buffer, by node spacing (median ns per load).</div>

| Node spacing | 128 B | 256 B | 512 B | 1 KB | 2 KB | 4 KB | 16 KB | 64 KB |
|---|---|---|---|---|---|---|---|---|
| Lines touched | 1 GB | 512 MB | 256 MB | 128 MB | 64 MB | 32 MB | 8 MB | 2 MB |
| Sequential order | 7.79 | 15.8 | 30.6 | 11 | 39.4 | 37.6 | 14.6 | 15.4 |
| Random order | 109 | 110 | 109 | 109 | 109 | 109 | 109 | 77.7 |
| Random / sequential | 14.0x | 6.9x | 3.6x | 9.9x | 2.8x | 2.9x | 7.5x | 5.0x |

![Figure 9. Sequential and random order over the same nodes. The sequential order is faster at every spacing tested.](../plots/ai_resilience_stride_diag.png){width=74%}

**Result (measured).** The sequential order is 2.8 to 14 times faster than the random order at every spacing, so no tested stride removes the benefit of a predictable order. Prefetching is the likely source (**inferred**; no prefetch counter is available). H9a is **supported**. H9b, which expected less than a 2x difference at 16 KB and 64 KB, is **refuted** (7.5x and 5.0x). The random chain stays at DRAM latency at 16 KB spacing although its lines would fit in L2 by size. All its nodes share one in-page position, so cache-set conflicts are a likely reason (**hypothesis**; not tested here).

**Correction.** A random single-cycle permutation (Sattolo's algorithm) gives the prefetcher no pattern and still visits every node exactly once. The AI-resilience prediction ("nearly flat, a few ns to 1 GB") was **partly supported**: the values stay under 10 ns but rise 12x from the L1 value.

**Two further flaws found by auditing the first session's own results.** These were not planned.

| Flawed design | Symptom | Correction and effect |
|---|---|---|
| Read kernels limited by their own work: four accumulator chains (sequential) and a random-number generator inside the loop (random) | L1 read stopped at 142 GB/s; "random" stayed near 94.1 GB/s from 16 KB to 16 MB, giving an 8 MB ratio of 1.2x | Eight accumulators and cheaper address generation: L1 211 GB/s, 8 MB ratio 1.7x |
| "Super against Performance" using the background policy | Core type and clock changed together | Conditions H and B separate them (Section 4) |

The same audit also called the regular TLB layout flawed because of cache-set effects. That was not demonstrated here and is withdrawn; Section 2.2 reports both layouts.

# 6. Negative and failure cases

**Thread QoS is not isolation.** Section 3.3: no thread QoS class changed the worker's CPU share under load. The control that sets QoS on the main thread after the workers have started, so that it never reaches them, gives the same numbers as the correct design (Table 8). A result-only check cannot catch that bug; reading the class back inside each worker can.

**A scheduling experiment that measured the memory compressor.** The 36-thread DRAM chase fell to far below half the 18-thread rate and retired a median of 184 instructions per load in the main run (default QoS; single thread repetitions 4 to 1,954), against 3.48 at 18 threads. Extra instructions inside a three-instruction loop mean the kernel was working in the timed region. A follow-up diagnostic, added after seeing this, varied the buffer size (Table 12).

<div class="cap tcap">Table 12. Follow-up diagnostic for the 36-thread memory runs (medians of 3 invocations).</div>

| Threads | Buffer per thread | Total | Instructions per load | Rate per thread (M loads/s) | System page decompressions per invocation (millions) |
|---|---|---|---|---|---|
| 18 | 64&nbsp;MB | 1.1&nbsp;GB | 3.56 | 8.8 | 0.04 |
| 18 | 256&nbsp;MB | 4.5&nbsp;GB | 3.59 | 8.43 | 0.04 |
| 36 | 64&nbsp;MB | 2.2&nbsp;GB | 3.63 | 4.43 | 0.05 |
| 36 | 256&nbsp;MB | 9.0&nbsp;GB | 693 | 0.309 | 28.39 |

The same 36-thread, 256 MB configuration gives 693 instructions per load here and 184 in the main run. These are separate runs of a result that depends on paging activity at the time (invocation medians here range from 672 to 1,011), so neither value is a property of the benchmark.

With 36 threads and 64 MB each, instructions per load are normal and the per-thread rate is half the 18-thread rate, which is plain time slicing. At 256 MB each (9 GB in total), the system decompressed millions of pages during each invocation. The cause is memory pressure (**measured** as system paging activity; the host had about 22 GB of swap in use from other programs). The 36-thread DRAM points are excluded from every conclusion. The pointer buffers are mostly zeros, which probably makes them easy to compress (**hypothesis**).

**Starvation.** Under load, `taskpolicy -b` completes work 57 times (compute) to 89 times (DRAM) slower than a default-QoS worker under the same load. A benchmark started that way can look hung, and its p99 comes from only 10 or 20 chunks.

**Migration.** With all cores busy, most large-working-set repetitions ran partly on each core type, so Figure 8 cannot compare core types above a few MB.

# 7. Hypothesis scorecard

Hypotheses are in `docs/HYPOTHESES.md`, committed before the data they predict. The round-1 QoS set (H2) was written after short pilot probes. The round-2 set (H4 to H8) was written after the first session's results and two earlier projects on this machine were known, so several are informed predictions. H9 was written after the first draft of this report, before its control experiment.

<div class="cap tcap">Table 13. Hypothesis scorecard.</div>

| ID | Prediction | Verdict | Evidence |
|---|---|---|---|
| H1a | Latency plateaus for L1, L2, system cache, DRAM | Partly | L1 and DRAM yes; two L2 steps, no system-cache step |
| H1b | TLB onset 256 to 1024 pages, at least 10 ns at 65,536 | Partly | Onset yes; 13.4 ns (regular offsets), 7.2 ns (random) |
| H1c | Sequential at least 3x random in L2 and DRAM; triad within 30% | Partly | DRAM yes; L2 1.7x; triad +38%; strides not retested |
| AI | Sequential chase nearly flat | Partly | Under 10 ns to 2 GB, but not flat |
| H2a | Idle thread QoS under 3% apart | Supported | 0.5% |
| H2b | Background policy 2.5x to 4x, IQR under 10% | Partly | 3.22x to 3.32x; IQR up to 13% |
| H2c | Thread scaling and oversubscription | Partly | 6 threads lose 7.5% (predicted at most 5%); rest holds |
| H2d | Thread QoS does not change share under load | Supported | 0.47 to 0.48 |
| H2e | Background policy starved, p99 over 100x | Supported | 0.85% CPU, 414x |
| H3 | Core-type ratio peaks at 8 to 16 MB | Partly | Peak there; larger one at 128 KB |
| H4a | Plain thread at least 95% on Super, 4.3 to 4.7 GHz | Supported | 100%, 4.57 GHz |
| H4b | Background policy: off Super, 1.0 to 1.8 GHz, same cycles | Supported | 1.45 GHz, 4.02 against 4.00 cycles |
| H4c | Four or more background threads mostly leave Super | Supported | Mean Super share 0.33 at 4, 0.11 at 36 |
| H4d | Default and background share within 0.05 under load | Supported | 0.011 |
| H5 | Translation penalty 4 to 12 ns | Supported | 7.2 ns |
| H6a-c | L1 at least 200 GB/s; ratios 1.5x to 3x (L2), over 3x (DRAM) | Supported | 211 GB/s; 1.7x; 12.2x |
| H7a-c | Interaction predictions | Supported | Section 4 |
| H8 | First-session values reproduce within 10% | Supported | Largest difference 3.4% (Table 14) |
| H9a | Same nodes, 128 B to 1 KB: random at least 2.5x sequential | Supported | At least 3.6x |
| H9b | Same nodes, 16 and 64 KB: under 2x | Refuted | 7.5x and 5.0x |

# 8. Limitations

- **No pinning and no governor.** Core type is verified after the fact; the specific core and cluster are unknown.
- **No miss counters.** Cache and TLB boundaries and every statement about prefetching are inferred from timing.
- **Private counter interface.** `thread_selfcounts` is undocumented and may change. It passed the known-answer tests and agrees with Instruments on this OS version only.
- **One machine, one fixed permutation seed.** Variation between permutations and between machines was not measured.
- **Host not idle.** Desktop applications and the AI coding session were open and swap was heavily used; this broke the 36-thread memory runs and may add noise elsewhere.
- **Condition H depends on a trick.** Spinners keep the Super cores busy; they may also share the system-level cache and memory with the measured thread.
- **p99 values** come from at most 200 chunks, and from 10 or 20 in the starved cases.

# 9. Reproducibility

From `Project-A1/`, on AC power with Low Power Mode off:

- `./scripts/run_all.sh` rebuilds, tests and runs everything (about 70 minutes), then regenerates processed data and plots. `QUICK=1` runs a reduced version into `quick/`.
- `./scripts/make_plots.sh` rebuilds processed data and plots from the saved raw data without measuring; it reproduced the processed files byte for byte.
- `python3 scripts/build_report.py && python3 scripts/make_pdf.py` fills every number in this report from the saved data and renders the PDF.

Raw data are in `data/raw/` (first session in `data/raw/session_20261006/`), processed tables in `data/processed/`, environment captures in `data/env/`. The README maps each table and figure to its script and file.

<div class="cap tcap">Table 14. Headline values of the 6 October session (macOS 26.5.2) repeated on 11 December (macOS 27.0.1).</div>

| Metric | 6 October | 11 December | Difference |
|---|---|---|---|
| L1 random chase, 4 KB (ns) | 0.6555 | 0.6556 | 0.0% |
| random chase, 1 GB (ns) | 110.5 | 108.7 | -1.6% |
| sequential chase, 1 GB (ns) | 7.79 | 7.973 | 2.3% |
| compute, plain, 1 thread (M/s) | 1142 | 1142 | -0.0% |
| compute, taskpolicy -b (M/s) | 343.5 | 355.3 | 3.4% |
| background slowdown (x) | 3.325 | 3.215 | -3.3% |

# Appendix A. AI-use note

- **Tool.** Claude Code (model Claude Sonnet 5.5), in two sessions: 6 October and 11 December 2026.
- **What the AI did.** It wrote the benchmarks, tests, scripts and plots; designed the sweeps and wrote the hypotheses; ran every measurement and probe on the student's machine; analysed the data; and wrote this report and the repository documents.
- **What the student supplied.** The assignment and task brief, the instruction to keep the two mechanisms, the choice to frame core types as Super against Performance (first session), a review of the first draft listing four problems (stride comparison, TLB explanation, placement cross-check, inconsistent statements), and the machine, plugged in for the final run with a request to leave it alone.
- **Problems found in the AI's own work.** Arithmetic-limited bandwidth kernels and the core-type/clock confound (Section 5); in the first draft of this report, an unsupported cache-set explanation for the TLB layouts and a stride comparison across different line counts, both raised in review; a power check that looked for a setting name macOS 27 no longer uses; in the first session, an unsupported explanation in a code comment and an experiment started by accident and discarded.
- **Where expectations were wrong.** One L2 plateau, a larger stride defeating the prefetcher, a larger TLB penalty with random offsets, little prefetch benefit at 16 and 64 KB spacing, no thread-scaling loss up to 6 threads, and a split by core type at 8 to 16 MB with 18 threads.
- **Checks by the AI.** Known-answer tests, an independent placement cross-check with Instruments, replication of first-session values, regeneration of processed data from raw, and report numbers filled by script from the saved data.
- **What the student independently tested or modified.** [TODO (student): describe what you ran, checked or changed yourself. The checklist in docs/AI_USE.md suggests items.]
