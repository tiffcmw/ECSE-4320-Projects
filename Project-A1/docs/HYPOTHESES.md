# Hypotheses (written before results)

Each section is committed before the corresponding data is collected. Verdicts (supported, partly supported, refuted) are added in `report/REPORT.md`, never edited here, so the original wording stays visible in git history.

Facts used from `ENVIRONMENT.md`: Super core L1D 128 KB, L2 16 MB; Performance core L1D 64 KB, L2 8 MB; line 128 B; page 16 KB. A command-line process with default QoS ran on a Super core in a trial xctrace capture (Phase 1), so Mechanism 1 data is expected to describe a Super core unless QoS is set otherwise.

## Phase 2: Mechanism 1 (cache and TLB behavior)

**Question.** How do pointer-chase latency and streaming bandwidth depend on working-set size, stride and access pattern, and where are the L1, L2, SLC, DRAM and TLB boundaries?

**Microbenchmark design.** E1a: random single-cycle chase, one node per 128 B line, working set 4 KB to 2 GB, 2 points per octave. E1b: fixed number of nodes n (so a fixed number of cache lines), placed either packed (stride 128 B) or one per 16 KB page (stride 16512 B, which also spreads cache sets), n from 16 to 65536, to separate TLB reach from cache capacity. E1c: sequential, strided and random reads plus a STREAM-like triad, single thread, 16 KB to 1 GB.

**Controlled variables.** Same binary and flags, default QoS, AC power, Low Power Mode off, shuffled order, 2 warmups, at least 10 timed reps, fixed permutation seed, timed region at least 20 ms, page faults in timed region recorded.

**Metrics.** ns per dependent load (median, IQR, min), GB/s, minor page faults in the timed region.

**Predictions (stated now, numbers are guesses to be checked).**

- H1a (latency plateaus). On a Super core: L1 plateau up to about 128 KB at 1.2 ns or less; L2 plateau from 128 KB to 16 MB at roughly 3 to 6 ns; a further plateau beyond 16 MB inside the SLC at roughly 10 to 30 ns; DRAM plateau at roughly 80 to 130 ns for working sets well above the SLC. Boundaries appear within a factor of 2 of the sysctl cache sizes. The SLC size is not in sysctl, so its edge is an output, not an input.
- H1b (TLB). For equal node counts, one-node-per-page latency exceeds the packed layout once the number of pages exceeds TLB reach. I predict the first penalty (L1 dTLB miss, L2 TLB hit) at roughly 256 to 1024 pages and a larger penalty (page walk) beyond roughly 4096 to 16384 pages, i.e. footprints of 64 to 256 MB with 16 KB pages. Penalty at 65536 pages: at least 10 ns above the packed layout.
- H1c (bandwidth and prefetcher). Sequential read bandwidth from L2 and from DRAM is at least 3x the bandwidth of random-line reads at the same working set, because the hardware prefetcher covers sequential streams and random reads depend on memory-level parallelism alone. Strided reads fall between the two and degrade as stride grows. The STREAM-like triad agrees with the sequential read within 30% in the DRAM regime.
- H1 expected failure modes: working sets entirely inside one level show a flat curve and teach nothing about the others; a stride-linked chase is predicted by the prefetcher and yields a flat, misleadingly low curve (this is the AI-resilience checkpoint, measured first and kept as `data/raw/chase_naive_*`); first-touch page faults inflate timings if initialization does not touch every page.

**AI-resilience prediction (written before the first run).** The "obvious" chase (node i points to node i+1) will show a nearly flat latency curve of a few ns out to 1 GB, because sequential pointers are prefetchable. The corrected random single-cycle chase will show the steps predicted in H1a.

## Phase 3: Mechanism 2 (scheduling and isolation via QoS)

**Disclosure.** Before writing this section I ran short pilot probes (about 10 runs, not kept as results, `data/raw/coretype_*.csv` holds the placement probes) to learn what the tools can do. The pilots showed: (a) on an idle machine every thread QoS class ran on Super cores; (b) `taskpolicy -c background` and `taskpolicy -b` placed a process on Performance cores and slowed a compute loop about 3x; (c) a single thread with QoS background got the same CPU share as one with interactive under a 36-thread hog. The hypotheses below were written after seeing these, so they are weaker evidence than the Mechanism 1 predictions; the full runs below test them with controlled repetition, and anything the pilots already suggested is marked "pilot-informed".

**Question.** What do thread QoS classes (`pthread_set_qos_class_self_np`) and process-level policies (`taskpolicy -b`, `-c`) change in throughput, tail latency, run-to-run variance and CPU share for a fixed-work compute-bound loop and a memory-bound (DRAM pointer-chase) loop, alone, with N threads, and under competing load?

**Microbenchmark design.** `qos_loop`: 200 chunks of fixed work (compute: 1 M dependent 64-bit multiply-adds per chunk; mem: 8000 dependent loads per chunk over a 256 MB random single-cycle chase per thread). Per-chunk times give p50, p99, max. Wall and thread CPU time are recorded; `cpu_over_wall` shows how much of the elapsed time the thread actually ran.

**Controlled variables.** Same binary, QoS set inside the worker thread before measurement, per-thread buffers, start barrier, warmup excluded, 15 reps (3 shuffled rounds x 5), AC power, thermal state recorded. Competing load is a separate process (36 spinning compute threads at QoS user-interactive) so it can be isolated from the measured process.

**Predictions.**

- H2a (idle, thread QoS; pilot-informed). With no competing load, throughput of the compute loop and the memory loop differs by less than 3% across the five thread QoS classes, and all classes run on Super cores.
- H2b (idle, process policy; pilot-informed). `taskpolicy -b` and `-c background` slow the compute loop by 2.5x to 4x and the DRAM chase by 2x to 4x versus plain, with run-to-run IQR/median under 10%.
- H2c (threads). With N <= 6 threads per-thread throughput matches N = 1 within 5%. At N = 12 and 18 per-thread compute throughput stays within 10% of N = 1 (Performance cores at default policy run this dependent-chain loop about as fast as Super cores, pilot-informed). At N = 36 (2x oversubscribed) per-thread `cpu_over_wall` falls to about 0.5 and p99 chunk time rises at least 10x.
- H2d (contention, thread QoS; pilot-informed). Under the 36-thread hog, thread QoS class does not change `cpu_over_wall` of the worker by more than 0.05 (all about 0.45 to 0.5), i.e. thread QoS is a hint, not isolation, for CLI processes.
- H2e (contention, process policy). Under the hog, `taskpolicy -b` reduces `cpu_over_wall` below 0.05 (isolation by starvation), and p99 chunk latency grows by more than 100x.
- Expected failure modes: QoS is a hint, so results can be non-deterministic; background policy can starve a benchmark so badly that fixed-work runs take minutes (handled by reducing chunk count and recording it); thermal throttling (flagged); placement is observed by xctrace only for sampled runs.

## Phase 4: Interaction (core tier x working-set size)

**Question.** Does moving a thread from a Super core to a Performance core change latency and bandwidth differently at different working-set sizes?

**Design.** Pointer-chase latency vs working set (E1a sizes) and bandwidth for three conditions: (S) plain process, observed on Super cores; (P) `taskpolicy -c background`, observed on Performance cores (but also a low-power policy, a confound); (18T) 18 plain threads, each with its own buffer, which lands threads on both tiers at default policy and is analyzed per thread by throughput signature. A fourth condition keeps `-c utility` (observed on Super) as a control for the clamp mechanism itself.

**Predictions (the original hypothesis, adapted).** H3: the Performance-to-Super ratio is smallest for L1-resident compute and widens when the working set exceeds the Performance L2 (8 MB) but not the Super L2 (16 MB), producing a ratio peak between 8 MB and 16 MB. Pilot-informed caveat: the pilots show a 3x slowdown for both compute and DRAM under policy (P), which suggests the ratio is nearly constant (a frequency effect), in which case H3 will be refuted for (P). For (18T), I predict that per-thread latency at 128 KB to 256 KB (above Performance L1D 64 KB, within Super L1D 128 KB) and at 8 to 16 MB splits into two groups, because the cache sizes differ by tier.

## Round 2 (2026-12-11): written before any round-2 code was run

**Disclosure.** These were written after reading all 2026-10-06 data (macOS 26.5.2) and the Project 1 and 2 reports on the same machine, so several are informed predictions, not blind ones. Each says what it leans on. No round-2 benchmark, counter reading or placement probe had been run when this section was committed; only the existing code was rebuilt and spot-run (1 GB random chase, about 109 ns) to audit it. Nothing above this line was edited. The machine is now on macOS 27.0.1.

**Why a second round.** The audit found: (1) the bandwidth kernels were limited by their own arithmetic in cache (4 accumulator chains in `read_seq`; the random number generator in `read_rand`); (2) the TLB layout used regular in-page offsets, which Project 2 showed adds cache-set effects; (3) the interaction compared Super cores against Performance cores under a low-power policy, so core tier and clock were confounded; (4) no per-measurement counters.

**New instrument.** Per-thread instructions, cycles and CPU time for each performance level, read with `thread_selfcounts` (a private, undocumented macOS interface). It must pass known-answer checks before it is used: a dependent add chain costs 1.0 cycles per add (within 10%); a chase step is 3 instructions.

### H4. Mechanism 2 seen through counters (leans on Oct 6 and Project 1)

- H4a. A plain single thread runs at least 95% of its cycles on perflevel0 (Super) at 4.3 to 4.7 GHz.
- H4b. Under `taskpolicy -b` or `-c background` less than 5% of cycles are on perflevel0 and the effective clock is 1.0 to 1.8 GHz. Cycles per multiply-add stay within 15% of the plain value, so the 3.3x slowdown is mostly clock.
- H4c. Thread QoS `background` with 4 or more threads puts less than 50% of the cycles on perflevel0, at a lower mean clock than QoS `default`.
- H4d. Thread QoS `default` and `background` under the 36-thread hog have CPU shares within 0.05 of each other (replicates H2d).

### H5. TLB penalty with random in-page offsets (leans on Project 2, about 7 ns)

- The translation penalty (one line per page at a random in-page offset, minus packed lines) at 65536 pages is 4 to 12 ns, smaller than the 18.5 ns of the old layout. Onset stays between 256 and 1024 pages.
- Expected failure mode: at small page counts the two layouts differ by less than the noise floor.

### H6. Bandwidth with kernels that are not arithmetic-limited

Both kernels now read every 16 B of each 128 B line, once per pass, in either sequential or random line order, so they move the same bytes and must produce the same checksum.

- H6a. Single-thread L1 sequential read is at least 200 GB/s (old kernel: 146).
- H6b. Sequential over random at 8 MB (L2) is 1.5x to 3x (old, flawed: 1.2x).
- H6c. Sequential over random at 1 GB is at least 3x.
- Expected failure mode: the random-order kernel is limited by address generation in L1, so L1 values for it are not interpreted if they fall below the sequential ones by a constant factor at every in-L1 size.

### H7. Interaction, with core tier separated from the low-power policy (main new test)

Conditions: **S** plain thread (Super, full clock). **H** thread at QoS utility while a separate process runs interactive-QoS compute spinners that occupy the Super cores (intended: Performance core, full clock, no low-power policy). **B** `taskpolicy -c background` (Performance core, low-power policy). A repetition counts for H or B only if at most 5% of its cycles were on perflevel0, and for S only if at least 95% were. The spinner count is chosen by a placement-only pilot that looks at counter shares and not at latency.

- H7a. For working sets up to 32 KB (inside both L1D caches), latency in core cycles is within 25% across S, H and B. H/S in ns is at most 1.25. B/S in ns is 2.5 to 4.5 and matches the clock ratio within 25%.
- H7b. H/S in ns is at least 3 somewhere in 96 KB to 128 KB (above the 64 KB Performance L1D, within the 128 KB Super L1D) and at least 3 somewhere in 8 MB to 12 MB (above the 8 MB Performance L2, within the 16 MB Super L2).
- H7c. In DRAM (256 MB and above) H/S in ns is at most 1.3, while B/S stays at least 2.5 (Oct 6: 3.2 to 3.4, so the second half is not blind).
- Reading if H7 holds: where a thread is scheduled changes latency little inside both caches or in DRAM, and a lot when the working set fits one tier's cache and not the other's.
- Expected failure modes: the scheduler rotates the measured thread back onto a Super core (such repetitions are rejected and counted); no spinner count gives stable placement, in which case H is reported as not measurable; spinners lower the Performance clock or share the system-level cache.

### H8. Replication across the OS upgrade

On macOS 27.0.1 the Oct 6 headline values reproduce within 10%: L1 latency 0.66 ns, random chase at 1 GB 110 ns, sequential chase at 1 GB 7.8 ns, background-policy compute slowdown 3.3x.

## Round 3 (2026-12-11): same-node control for the stride sweep, written before it was run

**Disclosure.** Written after the report was built. The sequential-stride values were known; no random chain at a stride other than 128 B (or the TLB layouts) had been run. Reason: a stride sweep over a fixed 1 GB buffer changes the number of lines touched (1 GB of lines at 128 B spacing, 2 MB at 64 KB), so large strides cannot be compared with the 128 B random chain.

**Design.** For each stride, the sequential chain and a random single-cycle chain over exactly the same node addresses, 1 GB buffer, 3 rounds of 5 repetitions.

**Predictions.**

- H9a. At 128 B to 1 KB spacing, the random chain is at least 2.5x slower than the sequential chain.
- H9b. At 16 KB and 64 KB spacing, the random chain is less than 2x slower than the sequential chain (little prefetch benefit once each node is on its own page).
- Expected failure mode: at power-of-two spacing all nodes share the same in-page position, so both orders can be dominated by cache-set conflicts and say little about the prefetcher.
