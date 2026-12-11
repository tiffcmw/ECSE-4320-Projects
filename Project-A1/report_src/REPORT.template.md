<div class="title">Cache/TLB Behavior, QoS Scheduling and Their Interaction on an Apple M5 Max</div>
<div class="subtitle">ECSE 4320/6320 Advanced Computer Systems, Track A Project A1</div>
<div class="date">December 11, 2026</div>
<div class="date">[TODO (student): author name or names]</div>

# Summary

Two mechanisms are studied on one machine: **cache, TLB and prefetcher behavior** (Mechanism 1) and **scheduling and isolation through thread QoS classes and `taskpolicy`** (Mechanism 2), plus the **interaction** between where a thread is scheduled and how large its working set is. All results come from runs on 11 December 2026 unless a table says otherwise.

- **Memory hierarchy (measured).** A dependent load on a Super core costs {{lat_4k}} ns up to 128 KB, then {{lat_512k}} ns, {{lat_2m}} to {{lat_8m}} ns, and {{lat_1g}} ns in DRAM. Spreading lines over 16 KB pages adds {{tlb_rand_65536}} ns (random in-page offsets) or {{tlb_reg_65536}} ns (regular offsets) at 65,536 pages.
- **Scheduling (measured).** On an idle machine the five thread QoS classes differ by {{qos_spread}}% for one thread. `taskpolicy -b` slows the same loop {{slow_compute_b}}x, almost exactly the clock ratio of {{clock_ratio}} ({{ghz_plain}} to {{ghz_bg}} GHz) at unchanged cycles per operation. Under contention, thread QoS class does not isolate: CPU share stays at {{hog_share_min}} to {{hog_share_max}} for every class.
- **Interaction (measured).** Moving a thread from a Super to a Performance core at full clock changes load latency by anywhere from {{HS_min}}x ({{HS_min_at}}) to {{HS_max}}x ({{HS_max_at}}), depending only on working-set size. Inside both L1 caches and in DRAM the change is under 10%.
- **Pitfall corrected.** A sequentially linked pointer chase reports {{naive_1g}} ns at 1 GB, {{naive_ratio_1g}} times too low, while passing every functional check.
- **Failure case.** A 36-thread memory-bound run measured the memory compressor, not the scheduler. The per-thread instruction counter exposed it.

Statements are marked as **measured** (read from saved data), **inferred** (a mechanism that fits the data but was not observed directly) or **hypothesis** (a prediction or an untested explanation).

# 1. Setup and method

<div class="cap tcap">Table 1. Hardware, software and run conditions (captured in <code>data/env/</code> before and after the run).</div>

| Item | Value |
|---|---|
| Machine | MacBook Pro (Mac17,6), Apple M5 Max, 36 GB unified memory |
| Cores | 6 "Super" (L1D 128 KB, L2 16 MB shared by 6) and 12 "Performance" (L1D 64 KB, L2 8 MB shared by 6) |
| Lines, pages, timer | 128 B cache lines, 16 KB pages, 24 MHz timebase ({{timer_res}} ns step, {{timer_over}} ns per call) |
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

**Timing and noise control.** Time is `mach_absolute_time` converted to ns; the timed regions of the chase and bandwidth benchmarks are at least 20 ms. A fixed-work loop has an interquartile range of {{noise_iqr}}% of its median. Configurations run in a new random order each round under `caffeinate`. Power and thermal state are recorded around every invocation, and a disturbed repetition is flagged and excluded ({{rows_throttled}} of {{rows_total}} rows). Repetitions with page faults inside the timed region are also excluded. Tables report medians; plot bands are interquartile ranges.

**Correctness and sanity checks** (all passed from a clean build, `data/diagnostics/test_harness.log`, {{tests_ok}} checks):

- Every pointer chase is verified to be one cycle visiting every node, and a deliberately broken chain is rejected.
- Sequential-order and random-order read kernels must give the same checksum as a scalar XOR; the triad has a known answer.
- The counter interface is accepted only after known answers: a dependent add chain costs {{add_cycles}} cycles per add (expected 1), and a chase step is {{chase_instr}} instructions (expected 3) and {{chase_cycles}} cycles in L1.
- The timed chase loop was checked in the disassembly: `ldr x25, [x25]; subs; b.ne`, each load depending on the previous one.
- Placement from the counters agrees with Instruments: share of CPU time on Super cores is {{xc_default}} for a plain thread, {{xc_bg1}} for a single background-QoS thread (two probes each), {{xc_taskpolicy}} under `taskpolicy -b`, and {{xc_bg4}} for four background-QoS threads (counter mean in separate runs: {{share_background_4}}).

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

{{table:latency}}

**Result (measured).** Latency is flat at 3 cycles up to 128 KB, matching the Super core's reported L1D. There are then two steps below the 16 MB L2 size: 12 cycles from about 180 KB to 1 MB, and 33 to 37 cycles from 1.5 MB to 8 MB. Past 16 MB latency ramps without a flat step until about 100 MB, then stays near {{lat_1g}} ns to 2 GB.

**Interpretation.** H1a is **partly supported**: the L1 edge and DRAM level are as predicted, the L2 level is not one plateau at 3 to 6 ns, and no separate system-level cache step can be read from the curve. The two L2 steps could be a nearer and a farther part of the shared L2 (**hypothesis**; no miss counters are available). The system-level cache size is therefore not reported.

## 2.2 TLB reach

![Figure 2. The same number of cache lines, packed or one per 16 KB page.](../plots/mech1_tlb.png){width=100%}

{{table:tlb}}

**Result (measured).** The paged layouts first cost more at 256 pages ({{tlb_rand_256}} ns over packed). A second rise starts between 2,048 and 4,096 pages. At 65,536 pages the random-offset layout adds {{tlb_rand_65536}} ns and the regular-offset layout {{tlb_reg_65536}} ns (the 6 October session measured {{tlb_old_session}} ns with the regular layout).

**Interpretation.** The two rises fit a first-level and a second-level TLB (**inferred**). The two paged layouts use the same number of lines and pages, yet their cost differs, so "paged minus packed" is not a pure translation cost. The cause of the difference is not known. It is not an uneven spread over in-page line positions: the regular layout puts exactly the same number of lines at each of the 128 positions, and random offsets do not. Physical addresses, which can decide placement in larger caches, are not visible. H5, which defined the penalty with random offsets, is **supported** as a measurement. H1b is **partly supported**: onset as predicted; its "at least 10 ns" is met with regular offsets and not with random ones.

## 2.3 Bandwidth and the prefetcher

![Figure 3. Single-thread bandwidth. Both read kernels move the same bytes and differ only in line order.](../plots/mech1_bandwidth.png){width=84%}

{{table:bw}}

**Result (measured).** In L1 both orders reach about {{bw_seq_32k}} GB/s ({{bw_l1_bpc}} bytes per cycle). At 8 MB sequential order is {{bw_ratio_8m}}x faster; at 1 GB it is {{bw_ratio_1g}}x faster ({{bw_seq_1g}} against {{bw_rand_1g}} GB/s). The triad holds {{bw_tri_1g}} GB/s in DRAM, {{triad_over_read}}% above the sequential read.

**Interpretation.** Bandwidth times unloaded latency estimates the lines in flight: about {{inflight_rand}} for random order and {{inflight_seq}} for sequential order (**inferred**, since loaded latency was not measured). Random order depends on the out-of-order window to overlap independent misses; sequential order also lets the prefetcher request lines ahead of the program. H6a to H6c are **supported**. H1c is **partly supported**: its L2 ratio and its 30% triad agreement both failed. That the triad's two independent read streams sustain more outstanding lines than one is an untested **hypothesis**.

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

{{table:idle}}

**Result (measured).** Thread QoS classes are within {{qos_spread}}% of each other, all on Super cores near 4.6 GHz. Both background process policies run entirely on Performance cores at about 1.4 GHz: compute is {{slow_compute_b}} to {{slow_compute_c}} times slower and the DRAM chase {{slow_mem_b}} to {{slow_mem_c}} times slower. Cycles per multiply-add barely change ({{cpu_plain}} against {{cpu_bg}}).

**Interpretation.** For this loop the slowdown is almost entirely clock: {{slow_compute_b}}x against a clock ratio of {{clock_ratio}}. The policy acts as a frequency and placement limit, not a time-share limit, since CPU time stays close to wall time. H2a, H4a and H4b are **supported**. H2b is **partly supported**: the slowdowns are in range, but one background case has an interquartile range of {{bg_iqr_max}}% of its median against a predicted maximum of 10%.

## 3.2 Many threads

![Figure 4. Per-thread throughput and p99 chunk time against thread count. The 36-thread memory-bound points are invalid (Section 6).](../plots/mech2_threads.png){width=94%}

{{table:threads}}

**Result (measured).** At default QoS, 4 to 18 threads lose {{drop_4}} to {{drop_18}}% per thread while cycles per operation stay at 4.0 and the clock drops from about 4.57 GHz to between 4.23 and 4.28 GHz. At 36 threads each gets half a core and p99 rises {{p99_ratio_36}}x. With four or more threads, QoS `background` moves most work off the Super cores and lowers the clock. From 6 threads up, the background threads together occupy only {{busy_bg_min}} to {{busy_bg_max}} cores, however many are started.

**Interpretation.** The loss up to 18 threads is a multi-core clock reduction, not scheduling overhead (**inferred** from unchanged cycles per operation). The ceiling near 6 cores suggests background threads are confined to about one cluster (**hypothesis**). A single background thread stays on a Super core, by both the counters and Instruments (Section 1); why four do not is not explained by these data. H4c is **supported**. H2c is **partly supported**: the prediction of no more than 5% loss up to 6 threads failed.

## 3.3 Under competing load

{{table:hog}}

**Result (measured).** Every thread QoS class gets {{hog_share_min}} to {{hog_share_max}} of a CPU with p99 near 20 ms (default and background differ by {{hog_share_diff}}). Background process policy gets {{hog_b_share}}% of a CPU, and its p99 chunk time is {{hog_b_p99}} ms, {{hog_b_p99x}} times the idle value. When it does run, it is on a Performance core at {{hog_b_ghz}} GHz, not at the idle policy's {{ghz_bg}} GHz.

**Interpretation.** A thread QoS class did not protect or restrain a command-line worker here. The process policy does restrain it, by starving it, which isolates the foreground load and nothing else. That clock is shared by a cluster busy with other threads would explain the {{hog_b_ghz}} GHz (**hypothesis**). H2d, H2e and H4d are **supported**.

![Figure 5. Share of cycles on Super cores and effective clock for the compute loop, from the per-thread counters.](../plots/mech2_placement_clock.png){width=90%}

# 4. Interaction: scheduling placement and working-set size

The first session compared a plain thread with one under `taskpolicy -c background`. That changes core type and clock together, so it cannot say which caused the difference. The second design separates them. A repetition is kept only if the counters show it ran on the intended core type ({{offtier}} latency repetitions were rejected; every point keeps at least {{lat_reps_min}}).

| Condition | How it is obtained | Observed |
|---|---|---|
| **S** | Plain thread | Super core, {{ghz_S}} GHz |
| **H** | Thread QoS `utility`, while another process runs 6 user-interactive spinners | Performance core, {{ghz_H}} GHz |
| **B** | `taskpolicy -c background` | Performance core, {{ghz_B}} GHz |

**Hypotheses.** H7a: up to 32 KB, cycles agree within 25% and B/S in time matches the clock ratio. H7b: H/S in time is at least 3 somewhere in 96 to 128 KB and somewhere in 8 to 12 MB. H7c: in DRAM, H/S is at most 1.3 and B/S at least 2.5. **Expected failure:** the scheduler moves the thread back to a Super core, or the spinners disturb the Performance clock or shared cache. A control running QoS `utility` without spinners stays on Super cores and differs from S by {{u_dev}}% (median over sizes).

![Figure 6. Load latency by condition, in time (top) and in core cycles (bottom), with ratios to S on the right.](../plots/inter_latency_tier.png){width=96%}

{{table:inter}}

**Result (measured).**

- **Inside both L1 caches** the three conditions take the same cycles (within {{h7a_cyc_dev}}%). H/S in time is at most {{h7a_HS}}; B/S is {{h7a_BS}}, against a clock ratio of {{h7a_clock}}.
- **At 128 KB**, which fits the Super L1D (128 KB) but not the Performance L1D (64 KB), H/S is {{i_HS_128k}}.
- **From about 1.4 to 6 MB** the Performance core is *faster* (H/S down to {{HS_min}}): its L2 hit takes about {{ic_H_4m}} cycles, against {{ic_S_4m}} on the Super core's second step. This was not predicted.
- **At 11 MB**, past the Performance L2 but inside the Super L2, H/S is {{i_HS_12m}}.
- **In DRAM** H/S is at most {{h7c_HS}}, while B/S stays at {{h7c_BS_min}} to {{h7c_BS_max}}.

**Interpretation.** The effect of the scheduling decision is set by the working set: placement alone is nearly free for L1-resident and DRAM-resident data, costs up to {{HS_max}}x where the data fits one core type's cache and not the other's, and helps slightly in a middle range. H7a to H7c are **supported**. The original, confounded prediction H3 (smallest ratio in L1, peak between 8 and 16 MB) is **partly supported**: the 8 to 16 MB peak exists, the larger peak at the L1 boundary was not predicted, and the L1 ratio is not the smallest.

In cycles, the low-power policy B is within about 20% of H outside roughly 6 to 50 MB (inside that range it needs up to twice as many), so most of its extra time is the lower clock. Its DRAM latency also takes about the same number of core cycles as H ({{ic_B_1g}} against {{ic_H_1g}}), so in time it is {{i_B_1g}} ns against {{i_H_1g}} ns. A DRAM access whose cost did not depend on the policy would have taken fewer cycles at the lower clock. The policy therefore appears to slow something outside the core as well (**hypothesis**: a slower memory fabric or lower request priority; neither can be observed without root).

![Figure 7. Read bandwidth by condition for both line orders.](../plots/inter_bandwidth_tier.png){width=100%}

{{table:interbw}}

**Bandwidth (measured).** At full clock the Performance core delivers {{ib_read_seq_l1_HS}} of the Super core's L1 bandwidth but {{ib_read_seq_1g_HS}} of its sequential DRAM bandwidth. Random-order DRAM reads fall to {{ib_read_rand_1g_HS}}, although single-load latency is equal there, which fits fewer misses in flight on the Performance core (**inferred**).

![Figure 8. Eighteen plain threads, one buffer each, coloured by the core type each repetition actually ran on.](../plots/inter_18threads.png){width=82%}

**All cores busy (measured).** With 18 plain threads the two core types separate at 128 KB per thread (Super {{t18_Super_128k}} ns, Performance {{t18_Performance_128k}} ns). Above a few MB per thread most repetitions migrate between core types, and from 12 MB all are near {{t18_12m}} ns. Six threads share each L2, so per-thread capacity runs out far below the single-thread sizes (**inferred**). The round-1 prediction of two separate groups at 8 to 16 MB was wrong.

# 5. AI-resilience checkpoint: a plausible but flawed benchmark

**The design.** Link node *i* to node *i+1*, chase the pointers and divide time by the number of loads. It is the obvious way to write a latency benchmark: each load depends on the previous one, the compiler cannot remove it, the chain passes the single-cycle check, and results are very repeatable. It was run on purpose, with its outcome predicted in advance, before the corrected version.

**What it reports (measured).** {{naive_1g}} ns at 1 GB, against {{lat_1g}} ns for the random chain (Figure 1). Even at 16 MB it reads {{naive_16m}} ns against {{lat_16m}} ns.

**Diagnosis.** The disassembly shows the same dependent `ldr` loop for both layouts, so the compiler is not the cause. Only the data differ. In a stride sweep over a 1 GB buffer, the time per load at 128, 256 and 512 B spacing doubles with the spacing, a constant {{diag_rate_128}} to {{diag_rate_512}} GB/s of address range, as a prefetched stream would. The expected fix is a larger stride. A larger stride also touches fewer lines (2 MB of lines at 64 KB spacing), so each spacing is compared with a random chain over exactly the same nodes (Table 11, Figure 9).

{{table:stride}}

![Figure 9. Sequential and random order over the same nodes. The sequential order is faster at every spacing tested.](../plots/ai_resilience_stride_diag.png){width=74%}

**Result (measured).** The sequential order is {{diag_ratio_min}} to {{diag_ratio_max}} times faster than the random order at every spacing, so no tested stride removes the benefit of a predictable order. Prefetching is the likely source (**inferred**; no prefetch counter is available). H9a is **supported**. H9b, which expected less than a 2x difference at 16 KB and 64 KB, is **refuted** ({{h9b_16k}}x and {{h9b_64k}}x). The random chain stays at DRAM latency at 16 KB spacing although its lines would fit in L2 by size. All its nodes share one in-page position, so cache-set conflicts are a likely reason (**hypothesis**; not tested here).

**Correction.** A random single-cycle permutation (Sattolo's algorithm) gives the prefetcher no pattern and still visits every node exactly once. The AI-resilience prediction ("nearly flat, a few ns to 1 GB") was **partly supported**: the values stay under 10 ns but rise 12x from the L1 value.

**Two further flaws found by auditing the first session's own results.** These were not planned.

| Flawed design | Symptom | Correction and effect |
|---|---|---|
| Read kernels limited by their own work: four accumulator chains (sequential) and a random-number generator inside the loop (random) | L1 read stopped at {{old_bw_l1}} GB/s; "random" stayed near {{old_rand_16k}} GB/s from 16 KB to 16 MB, giving an 8 MB ratio of {{old_ratio_8m}}x | Eight accumulators and cheaper address generation: L1 {{bw_seq_32k}} GB/s, 8 MB ratio {{bw_ratio_8m}}x |
| "Super against Performance" using the background policy | Core type and clock changed together | Conditions H and B separate them (Section 4) |

The same audit also called the regular TLB layout flawed because of cache-set effects. That was not demonstrated here and is withdrawn; Section 2.2 reports both layouts.

# 6. Negative and failure cases

**Thread QoS is not isolation.** Section 3.3: no thread QoS class changed the worker's CPU share under load. The control that sets QoS on the main thread after the workers have started, so that it never reaches them, gives the same numbers as the correct design (Table 8). A result-only check cannot catch that bug; reading the class back inside each worker can.

**A scheduling experiment that measured the memory compressor.** The 36-thread DRAM chase fell to far below half the 18-thread rate and retired a median of {{mem_instr_36}} instructions per load in the main run (default QoS; single thread repetitions {{mem_instr_36_lo}} to {{mem_instr_36_hi}}), against {{mem_instr_18}} at 18 threads. Extra instructions inside a three-instruction loop mean the kernel was working in the timed region. A follow-up diagnostic, added after seeing this, varied the buffer size (Table 12).

{{table:pressure}}

The same 36-thread, 256 MB configuration gives {{mp_instr_36_256}} instructions per load here and {{mem_instr_36}} in the main run. These are separate runs of a result that depends on paging activity at the time (invocation medians here range from {{mp_instr_lo}} to {{mp_instr_hi}}), so neither value is a property of the benchmark.

With 36 threads and 64 MB each, instructions per load are normal and the per-thread rate is half the 18-thread rate, which is plain time slicing. At 256 MB each (9 GB in total), the system decompressed millions of pages during each invocation. The cause is memory pressure (**measured** as system paging activity; the host had about {{swap_used_gb}} GB of swap in use from other programs). The 36-thread DRAM points are excluded from every conclusion. The pointer buffers are mostly zeros, which probably makes them easy to compress (**hypothesis**).

**Starvation.** Under load, `taskpolicy -b` completes work {{hog_b_slow_compute}} times (compute) to {{hog_b_slow_mem}} times (DRAM) slower than a default-QoS worker under the same load. A benchmark started that way can look hung, and its p99 comes from only 10 or 20 chunks.

**Migration.** With all cores busy, most large-working-set repetitions ran partly on each core type, so Figure 8 cannot compare core types above a few MB.

# 7. Hypothesis scorecard

Hypotheses are in `docs/HYPOTHESES.md`, committed before the data they predict. The round-1 QoS set (H2) was written after short pilot probes. The round-2 set (H4 to H8) was written after the first session's results and two earlier projects on this machine were known, so several are informed predictions. H9 was written after the first draft of this report, before its control experiment.

<div class="cap tcap">Table 13. Hypothesis scorecard.</div>

| ID | Prediction | Verdict | Evidence |
|---|---|---|---|
| H1a | Latency plateaus for L1, L2, system cache, DRAM | Partly | L1 and DRAM yes; two L2 steps, no system-cache step |
| H1b | TLB onset 256 to 1024 pages, at least 10 ns at 65,536 | Partly | Onset yes; {{tlb_reg_65536}} ns (regular offsets), {{tlb_rand_65536}} ns (random) |
| H1c | Sequential at least 3x random in L2 and DRAM; triad within 30% | Partly | DRAM yes; L2 {{bw_ratio_8m}}x; triad +{{triad_over_read}}%; strides not retested |
| AI | Sequential chase nearly flat | Partly | Under 10 ns to 2 GB, but not flat |
| H2a | Idle thread QoS under 3% apart | Supported | {{qos_spread}}% |
| H2b | Background policy 2.5x to 4x, IQR under 10% | Partly | {{slow_compute_b}}x to {{slow_compute_c}}x; IQR up to {{bg_iqr_max}}% |
| H2c | Thread scaling and oversubscription | Partly | 6 threads lose {{drop_6}}% (predicted at most 5%); rest holds |
| H2d | Thread QoS does not change share under load | Supported | {{hog_share_min}} to {{hog_share_max}} |
| H2e | Background policy starved, p99 over 100x | Supported | {{hog_b_share}}% CPU, {{hog_b_p99x}}x |
| H3 | Core-type ratio peaks at 8 to 16 MB | Partly | Peak there; larger one at 128 KB |
| H4a | Plain thread at least 95% on Super, 4.3 to 4.7 GHz | Supported | 100%, {{ghz_plain}} GHz |
| H4b | Background policy: off Super, 1.0 to 1.8 GHz, same cycles | Supported | {{ghz_bg}} GHz, {{cpu_bg}} against {{cpu_plain}} cycles |
| H4c | Four or more background threads mostly leave Super | Supported | Mean Super share {{share_background_4}} at 4, {{share_background_36}} at 36 |
| H4d | Default and background share within 0.05 under load | Supported | {{hog_share_diff}} |
| H5 | Translation penalty 4 to 12 ns | Supported | {{tlb_rand_65536}} ns |
| H6a-c | L1 at least 200 GB/s; ratios 1.5x to 3x (L2), over 3x (DRAM) | Supported | {{bw_seq_32k}} GB/s; {{bw_ratio_8m}}x; {{bw_ratio_1g}}x |
| H7a-c | Interaction predictions | Supported | Section 4 |
| H8 | First-session values reproduce within 10% | Supported | Largest difference {{rep_max}}% (Table 14) |
| H9a | Same nodes, 128 B to 1 KB: random at least 2.5x sequential | Supported | At least {{h9a_min}}x |
| H9b | Same nodes, 16 and 64 KB: under 2x | Refuted | {{h9b_16k}}x and {{h9b_64k}}x |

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

{{table:replication}}

# Appendix A. AI-use note

- **Tool.** Claude Code (model Claude Sonnet 5.5), in two sessions: 6 October and 11 December 2026.
- **What the AI did.** It wrote the benchmarks, tests, scripts and plots; designed the sweeps and wrote the hypotheses; ran every measurement and probe on the student's machine; analysed the data; and wrote this report and the repository documents.
- **What the student supplied.** The assignment and task brief, the instruction to keep the two mechanisms, the choice to frame core types as Super against Performance (first session), a review of the first draft listing four problems (stride comparison, TLB explanation, placement cross-check, inconsistent statements), and the machine, plugged in for the final run with a request to leave it alone.
- **Problems found in the AI's own work.** Arithmetic-limited bandwidth kernels and the core-type/clock confound (Section 5); in the first draft of this report, an unsupported cache-set explanation for the TLB layouts and a stride comparison across different line counts, both raised in review; a power check that looked for a setting name macOS 27 no longer uses; in the first session, an unsupported explanation in a code comment and an experiment started by accident and discarded.
- **Where expectations were wrong.** One L2 plateau, a larger stride defeating the prefetcher, a larger TLB penalty with random offsets, little prefetch benefit at 16 and 64 KB spacing, no thread-scaling loss up to 6 threads, and a split by core type at 8 to 16 MB with 18 threads.
- **Checks by the AI.** Known-answer tests, an independent placement cross-check with Instruments, replication of first-session values, regeneration of processed data from raw, and report numbers filled by script from the saved data.
- **What the student independently tested or modified.** [TODO (student): describe what you ran, checked or changed yourself. The checklist in docs/AI_USE.md suggests items.]
