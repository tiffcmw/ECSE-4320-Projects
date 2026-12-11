# Project A3: approximate membership filters

Blocked Bloom, XOR and cuckoo filters in C, measured on an Apple M5 Max under macOS.

**Report:** `report/ProjectA3_Report.pdf`, also as `report/ProjectA3_Report.docx` (both built from `report_src/`;
edit the template, not the built files).

## Layout

| Path | Contents |
|---|---|
| `src/filters.h`, `src/filters.c` | The three filters |
| `src/common.h` | Clock, key generator, QoS, per-thread counters |
| `src/bench.c` | Benchmark runner: reads a job file, writes CSV |
| `tests/test_filters.c` | Correctness tests |
| `scripts/` | Build, experiment definitions, analysis, plots, report and PDF |
| `data/raw/` | One CSV per experiment from the final run, plus its session log. `superseded/` holds an earlier run that is not used |
| `data/processed/` | Summaries produced by `analyze.py` |
| `data/env/` | Hardware and OS capture, test logs |
| `plots/` | Figures (PNG and PDF) |
| `docs/HYPOTHESES.md` | Predictions, written before the experiments |
| `docs/AI_USE.md` | AI-use note and verification checklist |

## Requirements

macOS on Apple silicon (the code uses `mach_absolute_time`, `dsb`/`isb`, QoS classes and a private
per-thread counter call), Apple clang, Python 3 with matplotlib, `pandoc` and Google Chrome for the PDF, `python-docx` for the Word file (if the default `python3`
lacks it, set `DOCX_PYTHON` to an interpreter that has it).
The full run holds filters of up to 50 million keys; close memory-heavy applications if you can.

## Run

```sh
cd Project-A3
scripts/run_all.sh                # build, test (also with sanitizers), measure (~9 min), analyze, plot, PDF, docx
scripts/run_all.sh --no-measure   # regenerate everything from the saved raw data
```

Parts:

```sh
scripts/withlock.sh scripts/build.sh san       # build bench, tests and the sanitizer build
scripts/withlock.sh build/test_filters
python3 scripts/run_exp.py --quick             # small end-to-end check, writes data/raw/quick/
python3 scripts/run_exp.py lookup              # one experiment
```

Every build, test and benchmark takes the machine-wide lock `/tmp/ecse4320-bench.lock`
(`scripts/withlock.sh`), so that runs from different sessions do not overlap. `bench` refuses to run
without it. If a run was killed and the directory is left behind, remove it with
`rmdir /tmp/ecse4320-bench.lock` after checking that nothing else is measuring.

A new measurement writes new session files; `analyze.py` uses the newest session of each experiment.
Numbers will differ somewhat from the report, and the sentences that state verdicts are written by hand:
reread them after re-measuring.

## From report to data

| Report item | Processed file | Experiment |
|---|---|---|
| Tables 3, 4; Figure 1 | `fpr.csv`, `calib.csv` | `fpr`, `calib` |
| Table 5 | `fpr.csv`, `lookup.csv` | `fpr`, `lookup` |
| Tables 6, 7, 15; Figures 2, 3 | `lookup.csv` | `lookup` |
| Table 8; Figure 4 | `dyn.csv` | `dyn` |
| Table 9 | `maxload.csv` | `maxload` |
| Table 10 | `bloomfill.csv` | `bloomfill` |
| Table 11 | `build.csv` | `build` |
| Table 12 | `drop.csv`, `baddelete.csv` | `drop`, `baddelete` |
| Table 13; Figure 5 | `batch.csv` | `batch` |

Measured numbers in the report are filled in by `scripts/build_report.py`. Predicted thresholds,
design constants and the machine description are typed in the template.

## Reading the latency numbers

p50, p95 and p99 are percentiles of the **mean latency over 64 consecutive serialized lookups**, including
about 13 ns of loop, hash and barrier cost. They are not single-lookup tail latencies. The report,
Sections 1 and 7.2, explains why.

## Using the cuckoo filter

`cuckoo_insert` returns -1 when the table is too full and leaves the table unchanged.
Call `cuckoo_delete` only for keys that were inserted; anything else can remove another key's fingerprint.
