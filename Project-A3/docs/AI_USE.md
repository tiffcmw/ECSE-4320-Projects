# AI-use note, Project A3

## Tool

Claude Code (model Claude Sonnet 5.5), 11 December 2026.

## What the AI did

Effectively all of the work: hypotheses, the three filters, tests, benchmark runner, experiment design,
every build, test and measurement run on the student's M5 Max, analysis, figures, report text, README and
this file.

The student supplied the assignment, the machine and a task brief that named risks to handle: no false
negatives after deletes or failed inserts, comparisons at matched FPR or space, the 41 ns timer step, and
changing one variable at a time.

## What the student independently tested or modified

**TODO (student):** write this yourself. State only what you actually did.

## Corrections and surprises during the work

| What happened | What was done |
|---|---|
| The FPR measurement first reused the filter seed that Bloom calibration had searched on | Seeds separated before the saved runs |
| Cuckoo got faster with more negatives and XOR beat Bloom at 50M keys, against H3 and H4 | Kept as refuted; added branch-free queries to test the suspected cause (H11, one part of which was also refuted) |
| Timing in batches of 1 to 16 added a cost to XOR only | Cause not found. Primary batch changed from 16 to 64 and the whole suite rerun; the batch sweep is reported as a pitfall |
| The latency figure's shared axis hid the 50M panel | Axes made independent |
| The draft said all three build costs slow down alike | The data show XOR slowing much earlier; text corrected |

The first full run is kept in `data/raw/superseded/`. The change of primary batch size was made after
seeing its results.

## Revision after a second AI review

On 11 December 2026 a second AI reviewed the report and raised four points: qualify the 3.3x and 1.9x factors
(group B, 1M keys) and state how they vary; add a paragraph on cache behaviour; label the scope of the H4 and
H8 evidence; remove a nearly empty last page. Each was checked against the saved data before editing. The
check also found two claims scoped too widely ("XOR varies by at most 1.9% in every matched case" held for
group B only; "Bloom is slowest at 90%" fails in group C at 50M keys), which were corrected. No new
measurements were taken.

## Limits of the process

- H1 to H10 were written before any filter code, H11 after the first run. H11 was appended by the same shell
  command that then added the branch-free code and started the rerun. Nothing was committed, so no git
  history proves either ordering.
- Predictions were informed by published knowledge of these filters; they are not blind.
- The XOR peeling construction and cuckoo filter follow the published designs (Graf and Lemire, "Xor
  Filters"; Fan et al., "Cuckoo Filter"). These references were cited from memory and not fetched.
- The same AI wrote the code, the tests and the interpretation. Independent review has not happened.

## What to verify yourself before submitting

1. Add the author name or names (title page) and the section above, also in Appendix A of
   `report_src/REPORT.template.md`; then `scripts/run_all.sh --no-measure`.
2. Run `scripts/withlock.sh scripts/build.sh san` and both test binaries.
3. Read `cuckoo_insert` and `cuckoo_delete` in `src/filters.c`: can you explain why rollback restores the
   table, and why a never-inserted delete is unsafe?
4. Rerun one experiment (`python3 scripts/run_exp.py lookup`, a few minutes), ideally on an idle machine, and
   compare with Table 6.
5. Check one table cell by hand against its raw CSV.
6. Read the sentences marked **inferred** and **hypothesis**; no branch or cache counters support them.
7. Confirm that skipping concurrency, and the 0.76% / 3% stand-ins for the 1% / 5% targets, are acceptable
   under the course rules.
