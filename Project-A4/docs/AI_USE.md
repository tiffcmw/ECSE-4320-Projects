# AI-use note, Project A4

**Tool:** Claude Code (model Claude Sonnet 5.5), 11 December 2026.

## What the AI did

Everything in this folder: hypotheses, hash table, stress tests, benchmark, scripts, plots,
report and README. It also ran every build, test and measurement on the student's machine.

## What the student supplied

The assignment, a task brief that named specific risks to handle (resize and size counting,
identical conditions for both strategies, 128-byte padding, unequal core types, timer
resolution, missing counters), the machine, and closing iPhone Mirroring before measurement when
asked (other applications stayed open). Later, a list of four corrections to the report, which the
AI checked against the saved data and applied.

## What the student independently tested or modified

[TODO (student): describe what you ran, checked or changed yourself. Leave nothing here that you
did not do.]

## Problems found in the AI's own work during the project

| Problem | How it showed | Change |
|---|---|---|
| Striped table resized during a steady workload while the global one did not | Different bucket counts in a trial run | Fixed-capacity tables for steady workloads, with a test |
| Growth experiment size sat on the resize threshold | Strategies ended with different bucket counts | N changed to 786,432 |
| `malloc` inside the critical section | Striped update slower on 2 threads than on 1; call-stack samples | Per-thread node cache; `malloc` kept as a measured variant |
| Main thread spun with 18 workers in the insert harness | Insert throughput collapsed at 18 threads | Main thread sleeps; full suite rerun |
| Peak at 6 threads not tied to the stripe count in the text; shared-counter cost stated too firmly; no insert-only recommendation; unclear sentence about s | The student's list of corrections | Report text revised; no new measurements |
| Several predictions were wrong | Measured results | Reported as refuted (see the scorecard) |

## Verification checklist for the student

- [ ] `scripts/withlock.sh scripts/build.sh all` and `scripts/withlock.sh python3 scripts/run_tests.py` pass on your machine.
- [ ] Read `src/htable.c` and explain I1 to I5, the lock order, and why `ht_find` copies the value.
- [ ] Run one bug build (`build/bug_stale_bucket_tsan 1 5000`) and read the TSan report.
- [ ] Re-run one configuration from Table 3 with `build/bench` and compare.
- [ ] Check one figure against its CSV in `data/processed/`.
- [ ] Decide whether the inferred explanations (coherence, core groups) are ones you can defend.
- [ ] Add author names, and commit `docs/HYPOTHESES.md` with the rest (it has not been committed).
