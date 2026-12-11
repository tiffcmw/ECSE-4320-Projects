# Project A4 hypotheses

Written on 2026-12-11 10:02, before any hash table code was written or run. Only probes of the toolchain had been run (ThreadSanitizer works; no perf, xctrace or Valgrind). The predictions are informed, not blind: they use knowledge of the topic and of this machine from earlier projects (128-byte lines, 6 Super and 12 Performance cores, no pinning).

## Planned design

Chained hash table, 64-bit keys, 16-byte values, one pthread mutex per stripe. "Global" is the same code with 1 stripe; "striped" uses 1024 stripes. A bucket belongs to stripe (bucket index mod stripes). Dataset sizes N = 2^14, 2^17 and 2^20 keys with 2^14, 2^17 and 2^20 buckets; keys drawn uniformly from 2N.

Workloads: lookup (100% find), update (50% insert, 50% erase), mixed (70% find, 15% insert, 15% erase), insert (fill an empty table with N distinct keys). Threads 1, 2, 4, 6, 8, 12, 16, 18. A "nolock" control runs the lookup workload with no locking (safe because nothing writes).

## Predictions

- **H1 Global mutex does not scale.** For every workload and size its throughput at 18 threads is below its throughput at 1 thread; for lookup at N = 2^14 it is below half.
- **H2 Cost at one thread.** At 1 thread, global and striped are within 10% of each other.
- **H3 Striped lookup.** Speedup at 6 threads is at least 4x at every N. At 18 threads striped reaches between 50% and 90% of the nolock control.
- **H4 Writes scale worse.** At 18 threads striped speedup is highest for lookup, lower for mixed, lower still for update.
- **H5 Size.** Striped throughput falls as N grows, and its speedup at 18 threads is higher at N = 2^20 than at N = 2^14.
- **H6 Unequal cores.** The nolock control gains less than 3x from 6 to 18 threads. An Amdahl fit against the thread count therefore reports a larger serial fraction than a fit against the nolock capacity curve.
- **H7 Stripe count.** At 18 threads, mixed workload, throughput rises with the stripe count up to about 256 and changes by less than 10% from 1024 to 4096. The share of contended lock acquisitions falls roughly in proportion to 1 / stripes.
- **H8 Tail latency.** At 18 threads, mixed workload, the global mutex p99 is at least 10x the striped p99.
- **H9 False sharing, counters.** With 2 or more threads, per-thread counters 8 bytes apart are at least 5x slower per increment than counters 128 bytes apart. 64 bytes apart is still at least 2x slower, because the line is 128 bytes. 128 and 256 bytes are within 10% of each other.
- **H10 False sharing, lock array.** With 1024 stripes, packing the stripe locks (neighbours share a line) instead of padding them to 128 bytes changes throughput by less than 10%, because random keys rarely send two threads to neighbouring stripes at once. With 16 stripes at 18 threads, packed is at least 10% slower.
- **H11 Size counter hot spot.** Keeping one shared atomic size counter, instead of a count per stripe, lowers striped update throughput at 18 threads and N = 2^14 by at least 20%.
- **H12 Growth.** Filling a table that starts with 4096 buckets and resizes as it goes is at least 25% slower than filling a pre-sized table (striped, 6 threads, N = 2^20).
- **H13 Injected bugs.** Choosing the bucket before taking the lock (stale after a resize) and updating a shared size without protection are both reported by ThreadSanitizer, and both make the stress test's final checks fail in at least one of 20 runs without the sanitizer.

## Changes made 2026-12-11 10:07, after quick pipeline checks (single short runs) and before the measurement run

- Steady-state benchmarks use fixed-capacity tables. A trial run showed the striped table resizing during a mixed workload while the global one did not, because per-stripe load estimates are noisy. Resizing is covered by the stress tests and by the H12 experiment.
- H12 uses N = 786432 instead of 2^20: at 2^20 the striped table crosses the resize threshold once more than the global one. "Pre-sized" means a fixed table with the same final bucket count as the grown one (2^19); 2^20 buckets is also measured.
- The trial runs gave a first look at H9: at 6 threads, counters 64 bytes apart were no slower than 128 bytes apart. H9 is left as written; a 32-byte spacing was added to the sweep.

## Added 2026-12-11 10:33, after the first full run and call-stack samples, before the node cache was written or run

The first run showed striped write workloads that did not scale smoothly (update at 2 threads below half of 1 thread). Samples of that case showed time in libmalloc's internal lock and chunk lists: nodes are allocated with malloc inside the critical section. The final code recycles nodes through a per-thread cache by default and keeps malloc as an option.

- **H14a** For the striped update workload at 2 and at 4 threads (N = 2^14), the per-thread node cache gives at least 30% more throughput than malloc.
- **H14b** With the node cache, striped update and mixed throughput do not fall when going from 1 to 2, 2 to 4 and 4 to 6 threads (N = 2^14 and 2^20).
- **H14c** At 1 thread the two differ by less than 15%.

## Harness fix, 2026-12-11 10:46 (no prediction changed)

The second full run showed insert-only throughput collapsing at 18 threads with short rounds. Cause: the main thread spin-waited alongside the 18 workers. It now sleeps while waiting, and workers sleep between rounds. The whole suite was rerun.
