# AI-use note

## Tool

Claude Code (model: Claude Sonnet 5.5), one session on the student's machine, 2026-12-11.

## What the AI did

Working from the student's task brief, the AI:

- Wrote `docs/HYPOTHESES.md` before building or running any Project A2 code.
- Wrote all of `src/`, `tests/` and `scripts/`. The FMA loop generator and the counter and QoS helpers are adapted from Projects 1 and A1, which were also AI-assisted.
- Ran every build, test, sanitizer run and benchmark, analysed the data and made the plots.
- Wrote the report, the README and this note.

## What the student supplied

The assignment, the task brief (scope, integrity rules, lock protocol), the machine, and the review points below. No `sudo` command was needed.

## Points from a second AI review

The student passed on four points from a second AI review of the first version. Claude Code checked each against the code and data before changing anything, then reran the whole pipeline.

| Point | What the check showed | Change |
|---|---|---|
| H6 was marked supported | Scalar row-major over column-major was about 2x, below the predicted 3x | Marked partly supported |
| "Reorder toward banded or blocked structure" | Only separately generated matrices had been compared | Reworded; says no reordering was tested |
| Static against dynamic was confounded | Static used 114-row blocks, dynamic 18-row blocks (`src/runtime.c`) | H2b written, matched-block experiment added, H2 updated |
| Figure 4 hard to read | 6.3 pt legend inside the axes, shrunk further on the page | Legend below the panels, larger text, drawn at printed width |

## What the student independently tested or modified

**TODO (student).** Fill this in yourself. It is intentionally empty. Update Appendix A of the report to match (`report_src/REPORT.template.md`, then `scripts/run_all.sh --no-measure`).

## Mistakes in the AI's own work

| Mistake | How it was found | Correction |
|---|---|---|
| SpMM handled leftover columns four at a time, so k = 16 ran with 4-wide tiles | Break-even at k = 16 was out of line with the other k | Widest tile that fits; `breakeven` and `smallthreads` rerun |
| Benchmark fed the column-major kernel a row-major B buffer | The result-sum comparison in `analyze.py` failed | `bench.c` transposes B; `tiling` rerun |
| First roofline plot put each sparse marker at the middle of its intensity range | Viewing the plot | Both ends marked |
| First report draft said the two core types have similar FMA rates, and called SpMV bandwidth-bound | Checking the text against the tables | Reworded |
| First report explained the static and dynamic gap by dynamic's smaller blocks | The matched-block run: small blocks cost cycles, but dynamic made it up | Reworded; the gap at m = 2048 is stated as unexplained |

Replaced data is kept in `data/raw/superseded/`.

## Weak points

- Cache explanations are inferred from timing; no miss counters.
- The counter interface (`thread_selfcounts`) is private and undocumented.
- Hypotheses were informed by earlier projects on the same machine. Nothing was committed, so their ordering is not recorded by git.
- The matched-block comparison covers one shape (m = 1944, n = k = 2048) and 18 threads.
- The AI checked its own work. No person has reviewed the code or numbers unless the section above says so.

## Verification checklist for the student

- [ ] Read the report and decide whether you agree with each verdict in Table 13.
- [ ] `scripts/withlock.sh scripts/build.sh && scripts/withlock.sh build/test_kernels` ends with "all tests passed".
- [ ] Read `src/kernels_simd.c`: the 6 x 16 micro-kernel and the SpMM tile are the core of the work.
- [ ] Rerun one headline value, for example `scripts/run_exp.py breakeven`, and compare `data/processed/breakeven.csv` after `scripts/run_all.sh --no-measure`.
- [ ] Check one table of the report against `data/processed/summary.csv`.
- [ ] Add your name or names and fill in the TODO above and in Appendix A.
