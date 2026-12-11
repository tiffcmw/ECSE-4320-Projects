# Project A3 hypotheses

Written on 2026-12-11, before any filter code was built or run. Only a timer probe had been run (the hardware counter is not usable from user code, so timing uses the 41.7 ns `mach_absolute_time` tick). The predictions are informed, not blind: they use knowledge of the filter papers and of this machine from Projects 1, 2, A1 and A2 (128-byte lines, 16 MB L2 on Super cores).

Filters: blocked Bloom (512-bit blocks), XOR (three segments, about 1.23 slots per key), cuckoo (4 slots per bucket, bounded evictions). bpe = allocated bits per stored key. Matched FPR groups: A about 3%, B about 0.76%, C about 0.095%.

- **H1 Space at matched FPR.** In groups B and C, bpe is lowest for XOR, then cuckoo (at load 0.95), then blocked Bloom. In group A blocked Bloom uses fewer bits than cuckoo.
- **H2 Blocking penalty.** A 512-bit blocked Bloom filter sized with the textbook formula for an unblocked filter overshoots its target FPR: by less than 1.2x at 5%, by more than 1.3x at 1% and by more than 2x at 0.1%.
- **H3 Negative share (one thread, group B, filter in cache).** XOR throughput changes by less than 10% across 0%, 50% and 90% negative. Cuckoo is at least 15% slower at 90% negative than at 0%, because a negative must check both buckets. Blocked Bloom is slowest at 50%, because its early exit becomes unpredictable.
- **H4 Large sets.** At 50 million keys (filters well beyond L2) blocked Bloom, which touches one line, has at least 1.5x the throughput of XOR, which touches three.
- **H5 Latency.** Within one lookup the line loads of XOR and cuckoo are independent and overlap, so at 50 million keys their median serialized latency is within 1.5x of blocked Bloom's. p99 of batch means is less than 2x the median for every filter.
- **H6 Cuckoo inserts.** Insert throughput at load 0.95 is at least 5x lower than at load 0.50. The first insert failure happens between load 0.94 and 0.98 for 12-bit and 16-bit fingerprints; 8-bit fingerprints fail earlier in large tables.
- **H7 Cuckoo deletes.** Delete throughput varies by less than 1.3x between load 0.2 and 0.95.
- **H8 Failure handling.** A cuckoo filter that discards the last evicted fingerprint when an insert fails loses one stored key per failure (a few may be hidden by an identical fingerprint). Rolling the evictions back gives zero false negatives. Deleting keys that were never inserted creates about one false negative for every such delete that reports success.
- **H9 Timing artifact.** Timing single lookups gives percentiles that are only multiples of 41.7 ns. As the batch size grows the measured p99 falls, because averaging hides the tail.
- **H10 Build cost.** XOR construction time per key at least doubles from 1 million to 50 million keys, because peeling makes random accesses to arrays that no longer fit in cache.

## Added 2026-12-11 05:43, after the first full run and before the branch-free variants were written or run

The first run contradicted H3 and H4: cuckoo lookups got faster as the negative share rose, and XOR out-ran blocked Bloom at 50 million keys. The suspected cause is the data-dependent early exit of the Bloom and cuckoo queries. These predictions test that, with branch-free queries on identical filters and query streams.

- **H11a** Branch-free Bloom and branch-free cuckoo change by less than 10% across 0%, 50% and 90% negative.
- **H11b** At 90% negative and 1 million keys, branch-free Bloom is at least 2x as fast as early-exit Bloom.
- **H11c** At 50 million keys and 90% negative, branch-free Bloom closes at least half of the gap between early-exit Bloom and XOR.
- **H11d** At 0% negative, branch-free cuckoo is faster than early-exit cuckoo.

## Timing change, same date

The first run also showed that with batches of 1 to 16 lookups XOR carries an extra cost per timed batch that the other filters do not (cause not identified). The final run uses batches of 64 as the primary latency measurement and records batches of 16 alongside.
