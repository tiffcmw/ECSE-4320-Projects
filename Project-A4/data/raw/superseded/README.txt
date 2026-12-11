First full run (10:22 to 10:32). Replaced because the code changed afterwards: nodes were allocated with
malloc inside the critical section, which made the write workloads measure libmalloc as well as the table
locks (see docs/HYPOTHESES.md, H14). Not used by the analysis.

run2/: second full run (10:34 to 10:46), with the node cache. Replaced because its insert and growth
experiments had a harness flaw: the main thread spin-waited with the workers, so at 18 threads there were
19 runnable threads on 18 cores and short rounds stalled (16K keys, 18 threads: 7 M/s instead of about 50).
Not used by the analysis.
