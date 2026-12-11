# Project A1: cache/TLB behavior, QoS scheduling and their interaction on an Apple M5 Max (ECSE 4320/6320)

## 1. Overview

Track A, Project A1 (Advanced OS and CPU Feature Exploration), measured on an Apple M5 Max (6 Super + 12 Performance cores, 128 B lines, 16 KB pages, macOS 27.0.1, bare metal).

1. **Mechanism 1:** cache, TLB and prefetcher behavior.
2. **Mechanism 2:** scheduling and isolation through thread QoS classes and `taskpolicy`.
3. **Interaction:** scheduling placement (core type and clock) against working-set size.

## 2. Report

[report/ProjectA1_Report.pdf](report/ProjectA1_Report.pdf). Section 5 is the AI-resilience checkpoint, Section 6 the failure cases, Section 7 the hypothesis scorecard, Appendix A the AI-use note (also [docs/AI_USE.md](docs/AI_USE.md)).

## 3. Layout

```
Project-A1/
  report/           final PDF; old/ holds the superseded first-session draft
  report_src/       REPORT.template.md (text) and REPORT.md (filled by scripts/build_report.py)
  src/              benchmarks: chase.c, bw.c, qos_loop.c, timer_noise.c and headers
  tests/            test_harness.c (correctness and counter known-answer tests)
  scripts/          build, run, experiment definitions (exp_*.py), analysis, plots, report build
  data/raw/         one CSV per experiment run; session_20261006/ is the earlier session
  data/processed/   medians, quartiles and counts per configuration
  data/env/         environment captured before and after the full run
  data/diagnostics/ test log, run log, disassembly, memory-pressure diagnostic
  plots/            PNG and PDF figures
  docs/             HYPOTHESES.md, METHODOLOGY.md, ENVIRONMENT.md, AI_USE.md; PLAN.md and NOTES_* are historical
```

## 4. Requirements

- Apple Silicon Mac. The report numbers need an M5 Max to reproduce; other chips run the code but have different caches and core types.
- Xcode command line tools (clang). Python 3 with numpy and matplotlib. No `sudo`.
- Optional: full Xcode, for the `xctrace` placement cross-check (`SKIP_XCTRACE=1` skips it).
- For the PDF only: pandoc and Google Chrome (Calibri is used if Microsoft Office is installed).

## 5. Build and run

Run from `Project-A1/`. Plug in AC power, turn Low Power Mode off, keep the lid open and leave the machine idle. The runner refuses to start otherwise.

```
./scripts/run_all.sh                 # full run, about 70 minutes: clean build, tests, experiments, plots
QUICK=1 ./scripts/run_all.sh         # reduced sweeps, same code paths, writes only to quick/
```

Without measuring (seconds, any power state):

```
./scripts/make_plots.sh              # processed CSVs and plots from the newest raw files
python3 scripts/build_report.py      # fill report_src/REPORT.md from data/
python3 scripts/make_pdf.py          # report/ProjectA1_Report.pdf
python3 scripts/make_docx.py         # report/ProjectA1_Report.docx (needs pip install python-docx)
```

A new full run adds timestamped raw files; plots and the report then use the newest ones. The report text states some conclusions in words (verdicts, comparisons), so reread it against the new numbers.

## 6. Report-to-file map

| Report item | Script | Data (`data/raw/` prefix, then `data/processed/`) | Plot (`plots/`) |
|---|---|---|---|
| Tables 1, 2 | `capture_env.py` | `data/env/` | |
| Section 1 checks | `tests/test_harness.c`, `disasm.sh` | `data/diagnostics/` | |
| Fig. 1, Table 3 | `exp_chase.py`, `exp_chase_naive.py` | `chase_random`, `chase_naive` | `mech1_latency_naive_vs_random` |
| Fig. 2, Table 4 | `exp_chase.py` | `chase_tlb` | `mech1_tlb` |
| Fig. 3, Table 5 | `exp_bw.py` | `bw` | `mech1_bandwidth` |
| Table 6 | `exp_qos.py` | `qos` to `qos_*.csv` | `mech2_idle_qos_policy` |
| Fig. 4, Table 7 | `exp_qos.py` | `qos` to `qos_*.csv`, `qos_placement_means` | `mech2_threads` |
| Table 8 | `exp_qos.py` | `qos` to `qos_*.csv` | `mech2_contention` |
| Fig. 5 | `exp_qos.py`, `probe_core_type.py` | `qos`, `coretype` | `mech2_placement_clock` |
| Figs. 6, 7, Tables 9, 10 | `exp_interaction.py` | `inter_latency`, `inter_bw` | `inter_latency_tier`, `inter_bandwidth_tier` |
| Fig. 8 | `exp_interaction.py` | `inter_18t` to `inter_18t_ns.csv` | `inter_18threads` |
| Fig. 9, Table 11 | `exp_chase_diag.py` | `chase_diag` | `ai_resilience_stride_diag` |
| Table 12 | `diag_mempressure.py` | `data/diagnostics/mempressure_*.csv` | |
| Table 14 | `compare_sessions.py` | `session_20261006/` to `replication.csv` | |

Table 13, the hypothesis scorecard, is written by hand in the template; its numbers are filled by `build_report.py`.

## 7. Platform limits

macOS has no `perf`, `taskset`, `numactl`, cgroups, hugetlbfs or THP, and this chip has no SMT or NUMA. None are emulated. QoS and `taskpolicy` are hints, not pinning. Counters come from a private interface (`thread_selfcounts`). A Linux track was not built.
