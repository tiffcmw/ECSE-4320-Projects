# Project A4: Concurrent Hash Table and Cache Coherence

A chained hash table in C (64-bit keys, 16-byte values, insert / find / erase) with a global mutex
and with lock striping, measured on an Apple M5 Max under macOS.

Report: [`report/ProjectA4_Report.pdf`](report/ProjectA4_Report.pdf) (Word copy: `report/ProjectA4_Report.docx`; source in `report_src/`).

## Layout

| Path | Contents |
|---|---|
| `src/htable.h`, `src/htable.c` | The table. Invariants, lock order and memory-safety assumptions are at the top of the header |
| `src/bench.c`, `src/common.h` | Benchmark (one configuration per process, one CSV row) |
| `tests/stress.c` | Randomized multithreaded tests against sequential references |
| `scripts/` | Build, test, measure, analyze, plot, report |
| `data/raw/` | Every run of the final session and `bugs.csv`; `superseded/` holds discarded sessions |
| `data/processed/` | Medians and quartiles made by `scripts/analyze.py` |
| `data/env/` | Machine capture before and after, test logs, TSan reports, call-stack samples |
| `docs/HYPOTHESES.md` | Predictions, written before the experiments they cover |
| `docs/AI_USE.md` | AI-use note and verification checklist |
| `plots/`, `report/`, `report_src/` | Figures, PDF, report template and filled Markdown |

## Requirements

macOS on Apple silicon, Apple clang (command line tools), Python 3 with `matplotlib`, `pandoc`,
and Google Chrome (prints the PDF; set `CHROME` if it is installed elsewhere). The PDF uses
Calibri from Microsoft Office when present. The Word copy also needs `python-docx`; if it lives in
a virtual environment, set `DOCX_PYTHON=/path/to/python`.

## Run

All commands run from `Project-A4/`.

```sh
scripts/withlock.sh scripts/build.sh all            # benchmark, tests, sanitizer and bug builds
scripts/withlock.sh build/stress 10 40000           # stress test: seeds, operations per thread
scripts/withlock.sh python3 scripts/run_tests.py    # plain, ASan+UBSan, TSan, injected bugs
python3 scripts/run_exp.py --quick                  # short end-to-end pass, data/raw/quick/
scripts/run_all.sh                                  # everything, about 15 minutes; use AC power and an idle machine
scripts/withlock.sh scripts/run_all.sh --no-measure # regenerate tables, figures and PDF from saved data
```

`withlock.sh` holds `/tmp/ecse4320-bench.lock` so that builds and benchmarks from other sessions
do not overlap; `run_exp.py` takes the same lock itself. `analyze.py` uses the newest session of
each experiment, so a new run replaces the report's numbers; the written conclusions in
`report_src/REPORT.template.md` must then be checked again.

## Report to data

| Report item | Processed file | Experiment (`run_exp.py`) |
|---|---|---|
| Fig. 1, Tables 3, 4 | `scaling.csv`, `insert.csv` | `scaling`, `insert` |
| Fig. 2, Table 5 | `stripes.csv` | `stripes` |
| Fig. 3, Table 6 | `scaling.csv`, `amdahl.csv` | `scaling` |
| Fig. 4, Table 7 | `latency.csv` | `latency` |
| Fig. 5, Table 8 | `fs.csv` | `fs` |
| Tables 9, 10 | `padding.csv`, `sizecount.csv` | `padding`, `sizecount` |
| Table 11 | `data/raw/bugs.csv` | `run_tests.py` |
| Table 12 | `alloc.csv` | `alloc` |
| Table 13 | `growth.csv` | `growth` |

## Limits

No cache-miss or coherence counters were collected (see `data/env/instruments_check.txt`), threads cannot be pinned, and the cycle
counts come from a private Darwin call (`thread_selfcounts`) that may change between OS releases.
