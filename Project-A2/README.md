# Project A2: dense and sparse matrix multiplication on an Apple M5 Max (ECSE 4320/6320)

A packed, blocked dense GEMM and a CSR times dense kernel (C, NEON, pthreads), with measurements of SIMD and threading speedup, break-even density, working-set transitions, a roofline, tiling and layout, sparsity structure and conversion cost.

**Report:** [report/ProjectA2_Report.pdf](report/ProjectA2_Report.pdf) (Word copy: [report/ProjectA2_Report.docx](report/ProjectA2_Report.docx)). Read it first.

## Layout

```
src/            kernels_simd.c, kernels_scalar.c, runtime.c (thread pool, generators, CSR conversion, drivers), bench.c
tests/          test_kernels.c (double-precision reference, randomized shapes)
scripts/        build, run, analysis, plotting and report scripts
data/raw/       one CSV per experiment and session (every timed sample); superseded/ keeps replaced data
data/processed/ summary.csv (medians and quartiles), breakeven.csv, amortization.csv, run_info.csv
data/env/       machine capture before and after, test log
plots/          figures (PNG and PDF)
report_src/     REPORT.template.md (text), REPORT.md (generated)
docs/           HYPOTHESES.md (written before the code ran), AI_USE.md
```

## Requirements

Apple Silicon Mac (measured on an M5 Max, macOS 27.0.1, Apple clang 21), Python 3.13 with numpy and matplotlib (numpy is only recorded in the environment capture). The PDF needs pandoc and Google Chrome. The Word copy needs pandoc and python-docx; if the default `python3` lacks it, set `DOCX_PYTHON` to an interpreter that has it. No sudo.

## Run

From `Project-A2/`:

```
scripts/run_all.sh                # build, tests, sanitizers, all experiments, analysis, plots, report
scripts/run_all.sh --no-measure   # from the saved raw data: analysis, plots, report
scripts/run_exp.py --quick        # short end-to-end check, written to data/raw/quick/
scripts/run_exp.py breakeven      # one experiment
```

Builds, tests and benchmarks take the lock directory `/tmp/ecse4320-bench.lock` so that they do not overlap other measurement work on the machine (`scripts/withlock.sh`). If a run is killed and leaves the lock behind, remove it with `rmdir`. A new measurement adds new files to `data/raw/`; the analysis uses the newest session of each experiment.

## Report to data

| Report item | Plot | Raw data (experiment name) |
|---|---|---|
| Table 3, Figure 1 | `speedup` | `speedup_*` |
| Table 4 | none | `sched_*` |
| Table 5, Figure 2 | `breakeven` | `breakeven_*` |
| Table 6, Figure 3 | `wset` | `wset_*` |
| Tables 7, 8, Figure 4 | `roofline` | `peaks_*`, `wset_*`, `breakeven_*`, `speedup_*` |
| Table 9, Figure 5 | `tiling` | `tiling_*` |
| Table 10, Figure 6 | `structure` | `structure_*` |
| Table 11, Figure 7 | `conversion` | `conversion_*`, `breakeven_*` |
| Table 12, Figure 8 | `failure` | `gather_*`, `smallthreads_*` |

Numbers in the report are filled in by `scripts/build_report.py` from `data/processed/`.

## Limits

macOS cannot pin threads, and no cache-miss counters are available. Accelerate is used only to validate results and for context. CSC, SpGEMM and the GPU extension were not done.
