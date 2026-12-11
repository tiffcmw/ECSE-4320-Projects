# AI-use note

## Tool

Claude Code (model: Claude Sonnet 5.5), in two sessions on the student's machine: 2026-10-06 and 2026-12-11.

## What the AI did

**2026-10-06.** Wrote the C harness, benchmarks, tests, runner, analysis and plotting scripts; wrote the plan and the round-1 hypotheses; ran every benchmark and placement probe; drafted a Markdown report (now `report/old/`).

**2026-12-11.** Working from the student's task brief:

- Audited the earlier work: rebuilt it, ran the tests, regenerated the committed processed data byte for byte, and listed what did not meet the requirements.
- Found two design flaws in its own earlier work and fixed them: bandwidth kernels limited by their own arithmetic, and an interaction test that changed core type and clock together. It also called a TLB layout with regular in-page offsets flawed; that was not demonstrated (see below). Also fixed a power check that looked for a setting name macOS 27 no longer uses.
- Added per-thread cycle, instruction and core-type counters (`thread_selfcounts`, private interface) with known-answer tests.
- Wrote the round-2 hypotheses and committed them before running the round-2 code (commit `a83b319`).
- Ran all measurements and probes, analysed them, and added one diagnostic after seeing an anomaly (36-thread memory runs hit the memory compressor).
- Wrote the report, the report build scripts, this note and the README.
- After a review of the first draft: added random-order controls for the stride sweep (prediction H9, committed first, commit `d1ee2f1`), withdrew the cache-set explanation of the TLB layouts, repeated the Instruments probe of a single background thread, and corrected statements about the instruction counts and the host state.

## What the student supplied or decided

- The assignment and the task brief for each session, including the integrity rules and the instruction to keep the two mechanisms.
- In the first session, the choice to reframe "performance vs efficiency cores" as Super vs Performance once the hardware was detected.
- In the second session, plugging in the machine for the full run, with a request to leave it alone (desktop applications and the AI session stayed open), and a review of the first draft listing four problems. No `sudo` command was needed or requested.

## What the student independently tested or modified

**TODO (student).** Fill this in yourself. It is intentionally empty. Update Appendix A of the report to match (`report_src/REPORT.template.md`, then rebuild).

## Flawed designs

| Design | How it was found | Correction | Evidence |
|---|---|---|---|
| Sequentially linked pointer chase (the required checkpoint; run on purpose, outcome predicted first) | Per-load time scaled with node spacing; known DRAM latency is of order 100 ns | Random single-cycle permutation | `data/raw/chase_naive_*`, `chase_random_*`, `chase_diag_*`, `data/diagnostics/chase_loop_disassembly.txt` |
| Bandwidth kernels limited by arithmetic (unplanned AI mistake) | Audit: random reads flat from 16 KB to 16 MB; disassembly | Eight accumulators, cheaper address generation | old: `data/raw/session_20261006/bw_*`; new: `data/raw/bw_*` |
| Cache-set explanation for the TLB layouts, stated without evidence (unplanned AI mistake) | Review; the regular layout is in fact even over in-page line positions | Explanation withdrawn; both layouts reported | `data/raw/chase_tlb_*` |
| Large strides compared with the 128 B random chain although they touch far fewer lines (unplanned AI mistake) | Review | Random chain over the same nodes at every spacing | `data/raw/chase_diag_20261211_031152.csv` |
| Core type compared under the background policy only (unplanned AI mistake) | Audit | Added a full-clock Performance-core condition | `data/raw/inter_latency_*` |
| 36 threads x 256 MB as a scheduling test | Instructions per load far above 3 | Excluded; diagnosed | `data/diagnostics/mempressure_*.csv` |

Other incidents from the first session: a code comment claimed a cause that a rerun did not support, and a syntax check started a full experiment by accident (killed, partial output removed). A pilot suggested that thread QoS does nothing; the full thread-count sweep showed otherwise.

## Weak points in the AI-produced material

- Cache, TLB and prefetcher statements are inferred from timing; no miss counters were available.
- The counter interface is private and undocumented.
- Round-1 QoS hypotheses were written after pilot probes; round-2 hypotheses were written knowing the first session's results.
- One fixed permutation seed; one machine.
- The AI checked its own work. No person has reviewed the code or the numbers unless the section above says so.

## Verification checklist for the student

- [ ] Read the report and decide whether you agree with each verdict in its scorecard.
- [ ] `./scripts/build.sh && ./build/test_harness` ends with "all tests passed".
- [ ] Rerun at least one headline value: `./build/chase --header --bytes 1073741824 --mode random --reps 5` (about 109 ns) and the same with `--mode seq` (about 8 ns).
- [ ] `./build/qos_loop --header --kind compute --reps 3` against `/usr/sbin/taskpolicy -b ./build/qos_loop --header --kind compute --reps 3` (about 3x slower).
- [ ] Check `report_src/REPORT.md` figures against `data/processed/` for a table of your choice.
- [ ] Add your name or names to the report and fill in the TODO above and in Appendix A.
