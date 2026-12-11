# Methodology

## Build

`scripts/build.sh` compiles every `src/*.c` and `tests/test_harness.c` with
`clang -O2 -std=c17 -Wall -Wextra -mcpu=native -pthread` (Apple clang 21.0.0). No `-ffast-math`. Benchmarks that must not be eliminated rely on loop-carried dependencies and a compiler barrier (`asm volatile("" :: "r"(v) : "memory")`). The machine code of the timed loops is written to `data/diagnostics/` by `scripts/disasm.sh`.

## Timing

- One clock everywhere: `mach_absolute_time()` converted to ns (`src/platform.h`, `now_ns`). Its tick is 1/24 MHz, so every timed region is at least 20 ms (chase) or 25 ms (bandwidth).
- E0 (`data/raw/noise_*.csv`) measures tick, call overhead and the spread of a fixed dependent multiply-add loop in each session.

## Per-measurement counters

`thread_selfcounts` (kind 4, time and cycles per performance level) gives instructions, cycles and CPU time of the calling thread, split into perflevel0 (Super) and perflevel1 (Performance). It is a **private, undocumented** Darwin interface with no SDK header; the declaration in `src/platform.h` follows XNU's `resource_private.h`. It needs no root. Before use it must pass two known-answer tests in `tests/test_harness.c`: a dependent add chain costs 1 cycle per add (within 10%), and a chase step retires 3 instructions (within 2%). Instruments (`xctrace`, "CPU Counters" template) is an independent cross-check of core type (`data/raw/coretype_*.csv`).

From these: effective clock = cycles / CPU time; Super share = perflevel0 cycles / all cycles. macOS offers no frequency control or governor setting, so clock is measured, not set.

There is no access to cache-miss or TLB-miss event counts without root, and none were used. Cache and TLB attributions rest on working-set and page-count sweeps.

## Placement and isolation (no pinning on macOS)

Thread affinity cannot be set. QoS classes and `taskpolicy` are **hints** to the scheduler. Placement is therefore measured per repetition, never assumed. In the interaction study a repetition is kept for conditions S and U only if at least 95% of its cycles were on Super cores, and for H and B only if at most 5% were; rejected repetitions are counted in `n_offtier`.

macOS has no `perf`, `taskset`, `numactl`, cgroups, hugetlbfs or transparent huge pages, and Apple Silicon has no SMT or NUMA. None of these are emulated. No virtual machine is involved.

## Noise control

- AC power with Low Power Mode off: `runlib.py` refuses to start otherwise, and flags any run during which power or thermal state changed (`throttled=1`, excluded from medians, kept in raw data). Each experiment runs under `caffeinate -dimsu`.
- `pmset -g therm`, `pmset -g batt` and the 1-minute load average are recorded around every invocation.
- Configuration order is reshuffled every round (fixed seed).
- Full profile: 3 rounds of 5 timed repetitions per point (15) unless stated; the sequential "before" chase uses 2 rounds, noise 3 invocations of 100 repetitions. Two warmup repetitions per invocation are discarded (one for the thread loops). Reported: median and interquartile range.
- The machine is a laptop in normal desktop use: desktop applications were open (a few percent CPU each, see `data/env/`), and swap was heavily used.
- `scripts/diag_mempressure.py` was added after the first full run to explain the 36-thread memory results (instructions per load far above 3). It is a diagnostic, not a pre-registered experiment.
- The stride diagnostic compares sequential and random order over the same nodes at each spacing (H9). It was repeated this way after the first report draft.

## Validity checks

- Every chase is verified as one cycle over all nodes before timing; the binary aborts otherwise.
- The bandwidth kernels in both line orders must XOR to the same value as a scalar reference (tests), so each reads every line exactly once.
- Timed regions record minor page faults; rows with a fault inside the timed region are excluded and counted (`n_faulted`).
- Known answers: an L1 dependent load is 3 cycles; DRAM latency is of order 100 ns.

## Sessions

| Session | Date | macOS | Use |
|---|---|---|---|
| round 1 | 2026-10-06 | 26.5.2 | earlier replicate only (`data/raw/session_20261006/`); no counters, old bandwidth kernels and TLB layout |
| round 2 | 2026-12-11 | 27.0.1 | all results in the report (`data/raw/`) |
