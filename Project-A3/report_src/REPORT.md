<div class="title">Membership Filters on an Apple M5 Max</div>
<div class="subtitle">ECSE 4320/6320 Advanced Computer Systems, Track A Project A3</div>
<div class="date">December 11, 2026</div>
<div class="date">Tiffany Cheng</div>

# Summary

A blocked Bloom filter, an XOR filter and a cuckoo filter were written in C and compared on one core. All results come from one run of the final code on 11 December 2026 (05:43 to 05:52).

- **Space (measured).** At an FPR near 0.095% XOR needs 12.30 bits per key, cuckoo 13.68 and blocked Bloom 15.66. Near 3% blocked Bloom (7.43) beats cuckoo (8.42).
- **Lookups (measured).** XOR had the highest throughput in every matched configuration and changes by at most 2.8% with the share of negative lookups. In group B at 1M keys, blocked Bloom slows 3.3x from 0% to 90% negative while cuckoo speeds up 1.9x. Across all groups and sizes these factors range from 1.0x to 4.0x (Bloom) and 1.2x to 1.9x (cuckoo), smallest at 50M keys. In group B, removing the early exit makes both flat.
- **Updates (measured).** Cuckoo inserts (12-bit) are 14x slower at load 0.95 than at 0.50 with 1M slots, 29x with 16M. Blocked Bloom never refuses an insert, but its FPR goes from 0.753% to 12% at twice the design size.
- **Pitfalls (measured).** A cuckoo filter that drops the last evicted fingerprint on a failed insert gets false negatives; so does deleting a key that was never inserted. Timing one lookup at a time gave XOR a mean 3.5 times its long-batch value.

Statements are marked **measured** (read from saved data), **inferred** (a mechanism that fits the data but was not observed directly) or **hypothesis** (untested). Predictions are in `docs/HYPOTHESES.md`: H1 to H10 were written before any filter code, H11 after a first run and before the code it tests.

# 1. Setup and method

<div class="cap tcap">Table 1. Hardware, software and run conditions (captured in <code>data/env/</code>).</div>

| Item | Value |
|---|---|
| Machine | MacBook Pro (Mac17,6), Apple M5 Max, 36 GB unified memory |
| Cores | 6 "Super" (L1D 128 KB, L2 16 MB shared by 6) and 12 "Performance" (L1D 64 KB, L2 8 MB shared by 6); 128 B lines, 16 KB pages |
| SMT | None: 18 physical and 18 logical CPUs |
| OS | macOS 27.0.1 (build 26A434), bare metal |
| Compiler and flags | Apple clang 21.0.0; `-std=c11 -O3 -mcpu=native` |
| Power and frequency | AC power, `powermode 0`; macOS has no governor or fixed-frequency setting |
| Threads and pinning | One thread (concurrency not implemented). Pinning is not available; the thread asks for QoS user-interactive, a scheduling hint, and lookups were observed to run on Super cores |
| Repetitions | Lookups 3 shuffled rounds of 3 samples; builds 3 rounds of 2; batch sweep, updates and Bloom fill 3; FPR 3 filter seeds; first failure 5 to 20 trials; misuse tests 5 |
| Host state | Not idle: desktop applications and AI coding sessions stayed open, about 22 GB of swap in use, 1-minute load 1.7 to 2.9; no thermal pressure in 2,913 raw rows |

**Keys.** Key number i is a bijective 64-bit mix of i. Stored keys use i from 0 to n - 1 and negatives use a disjoint range above 2^40, so no negative can be in the set.

**Throughput** loops over 2 million pre-generated lookups (positives uniform over the stored keys), so the core overlaps many lookups. **Latency** places a full barrier (`dsb ish; isb`) after every lookup so that none overlap. The clock ticks every 41.7 ns, longer than a lookup, so lookups are timed in batches of 64. A percentile here is therefore **a percentile of the mean latency over 64 consecutive serialized lookups**: it shows slow stretches, not the single slowest lookup, which this method cannot resolve. Values include about 13 ns of loop, hash and barrier cost (measured with the same loop and no filter access). Batches of 16 are in `data/processed/lookup.csv` (see Section 7 for why they are not primary).

**Matched comparison.** Fingerprint filters reach only discrete FPRs. Three groups were formed from widths whose FPRs nearly coincide, and the Bloom filter's bits per key and k were calibrated by search to the same FPR: group A about 3%, B about 0.76%, C about 0.095% (within 6%, 5% and 5%). So 0.1% is covered closely (group C), 1% only by 0.76% and 5% only by 3%. **The nominal targets cannot all be matched.** XOR keeps a w-bit fingerprint in each slot, and a key that was never stored is wrongly accepted when the three slots it reads combine to its own fingerprint, a chance of about 1 in 2^w. Since w is a whole number, each extra bit halves the FPR: 6.25% at 4 bits (6.25% measured), 3.13% at 5, 1.56% at 6, 0.78% at 7. The targets 5% and 1% fall between those steps. Cuckoo reaches in-between values only by lowering its load, which costs space. Only Bloom can be set to any target.

# 2. Implementation and correctness

<div class="cap tcap">Table 2. The three filters. All are written for this project.</div>

| Filter | Design | Operations |
|---|---|---|
| Blocked Bloom | One block of 512 bits (256 and 1024 for the block study) per key; k bit positions from multiply-shift hashes; returns on the first clear bit | insert, query |
| XOR | Three segments, 1.23 slots per key, packed w-bit fingerprints; peeling construction with new seeds on failure | build once over distinct keys, query |
| Cuckoo | Buckets of four packed f-bit fingerprints, 0 = empty; alternate bucket (H(fp) - i) mod m, so any bucket count works; at most 500 evictions; returns after the first matching bucket | insert, query, delete |

**Invariants.** No false negatives for any stored key. A failed cuckoo insert **undoes its eviction chain**, leaving the table bit for bit as before, so no stored fingerprint is lost. `cuckoo_delete` may only be called for keys that were inserted. XOR construction fails cleanly on duplicate keys.

**Checks** (4,722,188 passed, also under AddressSanitizer and UBSan). Every stored key is queried for all filters, widths and sizes from 1 key up; cuckoo tables are filled, half deleted, refilled and emptied; 200,000 random operations are compared with an exact reference; failed inserts are compared byte for byte; packed fields are tested at widths 1 to 16, and the four-lane match on 20,000 random buckets per width, weighted toward near-miss values; the deliberately unsafe insert is shown to be caught. The benchmark also verifies positives, and the analysis stops if any correctly used filter ever returned a false negative.

# 3. Space and accuracy

**Expectation (H1, H2).** In groups B and C: XOR smallest, then cuckoo, then Bloom; in group A Bloom beats cuckoo. Sizing a 512-bit blocked filter with the unblocked formula overshoots by under 1.2x at 5%, over 1.3x at 1% and over 2x at 0.1%.

![Figure 1. False positive rate against bits per entry, 1M keys. Left: the three filters (fingerprint widths 4 to 16; cuckoo at load 0.95 unless marked). Right: Bloom block size at equal bits and k.](../plots/space.png){width=100%}

<div class="cap tcap">Table 3. The matched-FPR groups (1M keys; FPR from 3 filter seeds x 20M independent negatives). Model: 2^-w (XOR), 1 - (1 - 1/(2^f - 1))^(8 load) (cuckoo), Poisson block loads (blocked Bloom).</div>

| Group | Filter | Parameters | Bits per entry | Measured FPR | Model |
|---|---|---|---|---|---|
| A | XOR | 5-bit | 6.15 | 3.12% | 3.12% |
| A | Cuckoo | 8-bit, load 0.95 | 8.42 | 2.93% | 2.94% |
| A | Blocked Bloom | 7.43 bits/key, k = 5 | 7.43 | 3% | 2.98% |
| B | XOR | 7-bit | 8.61 | 0.779% | 0.781% |
| B | Cuckoo | 10-bit, load 0.95 | 10.53 | 0.741% | 0.741% |
| B | Blocked Bloom | 10.55 bits/key, k = 7 | 10.55 | 0.757% | 0.749% |
| C | XOR | 10-bit | 12.30 | 0.0973% | 0.0977% |
| C | Cuckoo | 13-bit, load 0.95 | 13.68 | 0.0924% | 0.0927% |
| C | Blocked Bloom | 15.66 bits/key, k = 9 | 15.66 | 0.0952% | 0.0936% |

**Result (measured).** Measured FPR agrees with the model within 9.2% in all 81 configurations with at least 1,000 false positives. XOR is smallest at every matched FPR. In group B cuckoo and Bloom tie (10.53 and 10.55 bits); in group C Bloom needs clearly more. 16-bit XOR reaches 0.0015% at 19.7 bits.

**Interpretation.** XOR pays 1.23 slots per key and nothing else per probe. Cuckoo pays 1/0.95 and a 2f-bit penalty because a query compares eight slots, so it needs about three more fingerprint bits than XOR for the same FPR; at low precision that overhead outweighs its advantage over Bloom. Block loads in a blocked filter vary, and overfull blocks dominate the FPR once the target is small, so the curve bends away from the unblocked one (right panel). H1 is **supported** (with the tie in group B).

<div class="cap tcap">Table 4. Blocked Bloom sized with the unblocked formula (bits per key and k from the target), and the bits per key that 512-bit blocks need to actually reach the target (calibrated).</div>

| Target | Formula bits/key | k | Achieved, 256-bit | Achieved, 512-bit | Achieved, 1024-bit | Calibrated, 512-bit |
|---|---|---|---|---|---|---|
| 5% | 6.24 | 4 | 5.35% (1.07x) | 5.19% (1.04x) | 5.1% (1.02x) | 6.32 (+1%) |
| 1% | 9.59 | 7 | 1.34% (1.34x) | 1.17% (1.17x) | 1.09% (1.09x) | 9.94 (+4%) |
| 0.1% | 14.38 | 10 | 0.24% (2.40x) | 0.163% (1.63x) | 0.13% (1.30x) | 15.56 (+8%) |

**Result and interpretation (measured).** With 512-bit blocks the formula overshoots by 1.04x, 1.17x and 1.63x; reaching 0.1% takes 8% more bits than the formula says. H2 is **partly refuted**: the direction is right but the 512-bit penalty is smaller than predicted at 1% and 0.1%; the predicted size of penalty appears only with 256-bit blocks.

<div class="cap tcap">Table 5. Fingerprint width at 50% negative lookups: throughput (million/s), p99 (ns) and filter size.</div>

| Filter | Bits | Bits per entry | FPR | 1M: M/s | p99 | MB | 10M: M/s | p99 | MB |
|---|---|---|---|---|---|---|---|---|---|
| XOR | 8 | 9.84 | 0.389% | 464 | 23.4 | 1.2 | 382 | 29.9 | 11.7 |
| XOR | 12 | 14.76 | 0.0243% | 447 | 24.7 | 1.8 | 299 | 46.2 | 17.6 |
| XOR | 16 | 19.68 | 0.0015% | 444 | 27.3 | 2.3 | 264 | 62.5 | 23.5 |
| Cuckoo | 8 | 8.42 | 2.93% | 177 | 25.4 | 1.0 | 153 | 29.9 | 10.0 |
| Cuckoo | 12 | 12.63 | 0.185% | 171 | 25.4 | 1.5 | 143 | 38.4 | 15.1 |
| Cuckoo | 16 | 16.84 | 0.0116% | 173 | 28.6 | 2.0 | 132 | 46.2 | 20.1 |

**Fingerprint width (measured).** Each extra four bits costs about 4.2 bits per entry (cuckoo) or 4.9 (XOR) and divides FPR by about 16. At 1M keys width barely affects speed. At 10M keys wider fingerprints are slower (XOR 382 to 264 M/s) as the table grows past the 16 MB L2 (**inferred** from the sizes). Cuckoo below 8 bits loses inserts at load 0.95 (19 failures at 6 bits, 1 at 7, in 3 million inserts).

# 4. Lookup throughput and tail latency

**Expectation (H3, H4, H5).** XOR is flat across negative share; cuckoo is at least 15% slower at 90% negative than at 0%; Bloom is slowest at 50%. At 50M keys Bloom has at least 1.5x XOR's throughput. Serialized medians of XOR and cuckoo are within 1.5x of Bloom's, and p99 is under 2x p50.

![Figure 2. Throughput against negative-lookup share for the three matched groups and four set sizes. Bands: interquartile range.](../plots/lookup.png){width=80%}

<div class="cap tcap">Table 6. Group B (FPR about 0.76%), one thread. Throughput in million lookups/s with overlapping lookups; p95 / p99 in ns of the mean over a batch of 64 serialized lookups.</div>

| Keys | Filter | M/s 0% neg | 50% | 90% | p95 / p99, 0% | 50% | 90% |
|---|---|---|---|---|---|---|---|
| 1M | Blocked Bloom | 297 | 122 | 91.1 | 20 / 22 | 22 / 25 | 23 / 25 |
| 1M | XOR | 470 | 471 | 471 | 21 / 23 | 21 / 24 | 21 / 25 |
| 1M | Cuckoo | 149 | 173 | 278 | 25 / 27 | 23 / 27 | 23 / 25 |
| 5M | Blocked Bloom | 266 | 111 | 86.0 | 23 / 29 | 25 / 27 | 26 / 29 |
| 5M | XOR | 413 | 414 | 413 | 25 / 27 | 25 / 29 | 25 / 29 |
| 5M | Cuckoo | 137 | 155 | 244 | 30 / 33 | 27 / 31 | 27 / 29 |
| 10M | Blocked Bloom | 232 | 106 | 81.3 | 28 / 30 | 28 / 31 | 29 / 34 |
| 10M | XOR | 400 | 399 | 400 | 26 / 28 | 27 / 28 | 27 / 29 |
| 10M | Cuckoo | 133 | 148 | 233 | 33 / 37 | 30 / 33 | 31 / 34 |
| 50M | Blocked Bloom | 80.2 | 61.0 | 55.5 | 90 / 95 | 92 / 99 | 94 / 100 |
| 50M | XOR | 127 | 129 | 129 | 115 / 118 | 115 / 119 | 115 / 119 |
| 50M | Cuckoo | 81.0 | 83.5 | 101 | 122 / 130 | 108 / 114 | 113 / 118 |

![Figure 3. Serialized latency, group B: median and p99 of 64-lookup batch means. The vertical scales differ.](../plots/latency.png){width=100%}

**Result (measured).** XOR varies by at most 2.8% with negative share and is at least 1.19x faster than both others in every matched case. In group B at 1M keys Bloom falls from 297 to 91.1 M/s as negatives rise, while cuckoo rises from 149 to 278. At 50M keys XOR is 1.6x to 2.3x faster than Bloom in group B (1.4x to 2.7x over all groups). Bloom is slowest at 90% negative everywhere except group C at 50M, where it is slowest at 50%. Serialized latency tells a different story: at 50M keys (group B, 50% negative) Bloom's median is 80 ns against 100 for XOR and 96 for cuckoo (ratios 1.24 and 1.20). No configuration has p99 above 1.41x its median.

**Interpretation.** H3 is **refuted** for cuckoo and Bloom, H4 is **refuted**, H5 is **supported**. Bloom and cuckoo branch on data just loaded, and each mispredicted branch would discard work on the following lookups; XOR is straight-line code (**inferred**; no branch counters). H11 tests this.

## Does the early exit explain it? (H11)

**Expectation.** Branch-free Bloom and cuckoo change by less than 10% across negative share; at 1M keys and 90% negative branch-free Bloom is at least 2x faster; at 50M it closes at least half of the gap to XOR; branch-free cuckoo is faster at 0% negative.

<div class="cap tcap">Table 7. Early-exit against branch-free queries on identical filters and query streams (group B).</div>

| Keys | Query | M/s 0% neg | 50% | 90% | Instructions, 90% | Cycles, 90% |
|---|---|---|---|---|---|---|
| 1M | Blocked Bloom | 297 | 122 | 91.1 | 41.2 | 50.0 |
| 1M | Bloom, branch-free | 292 | 287 | 290 | 88.0 | 15.5 |
| 1M | Cuckoo | 149 | 173 | 278 | 48.0 | 16.4 |
| 1M | Cuckoo, branch-free | 351 | 352 | 352 | 47.0 | 13.0 |
| 1M | XOR | 470 | 471 | 471 | 42.0 | 9.74 |
| 50M | Blocked Bloom | 80.2 | 61.0 | 55.5 | 41.2 | 82.0 |
| 50M | Bloom, branch-free | 73.9 | 73.9 | 74.2 | 88.0 | 61.9 |
| 50M | Cuckoo | 81.0 | 83.5 | 101 | 48.0 | 45.5 |
| 50M | Cuckoo, branch-free | 101 | 102 | 102 | 47.0 | 45.2 |
| 50M | XOR | 127 | 129 | 129 | 42.0 | 35.5 |

**Result (measured).** Both branch-free queries vary by at most 2.4%. Bloom gains 3.2x at 90% negative and 1M keys, although it executes 88.0 instructions instead of 41.2: cycles drop from 50.0 to 15.5. Cuckoo gains 2.4x at 0% negative. At 50M keys branch-free Bloom closes only 25% of the gap to XOR.

**Interpretation.** The dependence on negative share comes from the early exit: **supported** by changing only that. The likely mechanism (**inferred**) is misprediction: an early-exit Bloom negative stops at an unpredictable probe, so more negatives mean more mispredictions. A cuckoo negative always falls through both tests, which is predictable, whereas a positive may match in either bucket. The remaining gap at 50M is not branches; XOR runs about half the instructions of branch-free Bloom, so more of its lookups fit in the core's window while waiting on memory (**hypothesis**). H11 is **supported** except the 50M prediction, which is **refuted**.

## Cache behaviour

**Lines per lookup (from the code, not counted).** Lines are 128 B. A Bloom lookup reads one 64 B block, always inside one line. XOR reads three slots in three different segments, so three lines. Cuckoo reads one bucket and, unless it matches there, a second: one or two lines for a stored key, two for a negative, and always two when branch-free. A read that crosses a line boundary adds a line, in about 2% of XOR reads and 5% of cuckoo bucket reads (calculated from the 4 and 8 byte loads).

**Size against cache.** Group B filters take 1.08 to 1.32 MB at 1M keys, 10.8 to 13.2 MB at 10M and 53.8 to 65.9 MB at 50M. All exceed the 128 KB L1; the 16 MB L2 can nominally hold them up to 10M, although the query keys (16 MB per throughput sample, 8 MB per latency sample) compete for it. The large rise in serialized latency comes at 50M (25 to 80 ns for Bloom), where most probes presumably go to memory (**inferred**).

**Why the rankings differ (inferred; no miss counters).** One serialized lookup waits for its slowest load. Bloom has one line to wait for; XOR waits for the slowest of three parallel misses, and early-exit cuckoo may add a second. That favours Bloom despite XOR's smaller table. In the throughput loop the loads of different lookups overlap, so what matters is how many lookups are in flight. At 50M keys the serialized median divided by the time per lookup in the throughput loop is about 13 for XOR, 8 for cuckoo and 5 for Bloom. This is an indication of overlap, not a measured concurrency (the two loops differ), and it fits XOR's branch-free code overlapping best.

# 5. Dynamic filters under load

**Expectation (H6, H7).** Cuckoo insert throughput at load 0.95 is at least 5x lower than at 0.50; first failures happen between 0.94 and 0.98 for 12 and 16 bits, earlier for 8 bits in large tables; delete throughput varies by less than 1.3x with load.

![Figure 4. Cuckoo insert and delete throughput, evictions and failed inserts against load factor.](../plots/dynamic.png){width=88%}

<div class="cap tcap">Table 8. Cuckoo filter, 12-bit fingerprints, median of 3 trials. Rates in million/s, evictions per insert (mean and p99), and the share of inserts that failed. Each point is a window of 1% of capacity; the insert rate and the eviction statistics include failed attempts (500 evictions each). Left: 1M slots; right: 16M slots.</div>

| Load | Insert | Delete | Evict | p99 | Failed | Insert | Delete | Evict | p99 | Failed |
|---|---|---|---|---|---|---|---|---|---|---|
| 0.05 | 188 | 277 | 0 | 0 | 0% | 98.2 | 141 | 0 | 0 | 0% |
| 0.20 | 96.3 | 151 | 0 | 0 | 0% | 73.2 | 109 | 0 | 0 | 0% |
| 0.50 | 69.4 | 90.8 | 0.031 | 1 | 0% | 51.0 | 62.7 | 0.03 | 1 | 0% |
| 0.80 | 36.9 | 74.6 | 0.916 | 9 | 0% | 16.4 | 48.2 | 0.923 | 9 | 0% |
| 0.90 | 17.3 | 74.5 | 4.35 | 30 | 0% | 6.42 | 47.7 | 4.34 | 30 | 0% |
| 0.95 | 4.98 | 74.5 | 19.9 | 116 | 0% | 1.77 | 47.3 | 19.7 | 117 | 0% |
| 0.96 | 3.03 | 74.5 | 34.3 | 202 | 0% | 1.02 | 47.5 | 34.5 | 201 | 0.0028% |
| 0.97 | 1.28 | 74.8 | 82.4 | 500 | 0.96% | 0.451 | 48.7 | 81.0 | 497 | 0.97% |

<div class="cap tcap">Table 9. Load factor at the first failed insert: mean (range) over the trials.</div>

| Slots | 8-bit | 12-bit | 16-bit | Trials |
|---|---|---|---|---|
| 4,096 | 0.972 (0.968 to 0.978) | 0.971 (0.963 to 0.978) | 0.971 (0.965 to 0.978) | 20 |
| 65,536 | 0.963 (0.956 to 0.967) | 0.966 (0.960 to 0.969) | 0.965 (0.962 to 0.969) | 20 |
| 1,048,576 | 0.956 (0.948 to 0.960) | 0.960 (0.956 to 0.963) | 0.961 (0.958 to 0.964) | 10 |
| 16,777,216 | 0.952 (0.951 to 0.954) | 0.957 (0.956 to 0.959) | 0.956 (0.952 to 0.959) | 5 |

**Result (measured).** At 1M slots inserts fall from 96.3 M/s at load 0.2 to 69.4 at 0.5, 17.3 at 0.9 and 4.98 at 0.95, following the mean evictions per insert (0.031, 4.35 and 19.9 at 0.5, 0.9 and 0.95). At 0.97 a share of inserts fail (3%, 0.97% and 0.9% for 8, 12 and 16 bits at 16M slots). First failures for 12 and 16 bits lie between 0.952 and 0.978; the mean falls as tables grow, and 8-bit is slightly lowest at 16M slots (0.952 against 0.957). Deletes fall 2.0x from load 0.2 to 0.95. The 50M-key lookup builds at load 0.95 met 2 failed inserts (group A) and 1 (group C); those keys were excluded from the positive queries. Deleting a key does not guarantee that it can be inserted again: across the delete-and-reinsert windows, 332 reinserts failed, all at loads 0.96 and 0.97, and each was reported to the caller.

Eviction-chain length is the cuckoo filter's measure of crowding; cluster-length statistics apply to quotient filters, which were not built.

**Interpretation.** H6 is **supported**. H7 is **refuted**: delete does not evict, but at low load the fingerprint is usually in the first slot of the first bucket and the scan is predictable, while at high load its position is effectively random (**inferred**). The shrinking first-failure load means a fixed target of 0.95 leaves little margin for large tables.

<div class="cap tcap">Table 10. Blocked Bloom filled past its design size (group B parameters).</div>

| Keys / design | Insert M/s, 1M | Insert M/s, 16M | FPR, 1M | FPR, 16M |
|---|---|---|---|---|
| 0.25 | 267 | 148 | 0.00053% | 0.00062% |
| 0.50 | 273 | 153 | 0.0237% | 0.024% |
| 0.75 | 282 | 149 | 0.189% | 0.191% |
| 1.00 | 284 | 153 | 0.753% | 0.76% |
| 1.25 | 286 | 152 | 2.03% | 2.04% |
| 1.50 | 286 | 151 | 4.27% | 4.3% |
| 2.00 | 272 | 151 | 12% | 12% |

**Blocked Bloom (measured).** Insert rate changes little with fill (267 to 286 M/s at 1M, 148 to 153 at 16M) and nothing ever fails. The cost shows up as accuracy: FPR is 0.753% at the design size, 2.03% at 1.25x and 12% at 2x. There is no delete.

# 6. Static against dynamic: build cost

**Expectation (H10).** XOR construction per key at least doubles from 1M to 50M keys.

<div class="cap tcap">Table 11. Construction cost in ns per key (median of 6; group B). The cuckoo filter is filled to load 0.95.</div>

| Keys | Blocked Bloom | XOR | Cuckoo | XOR peeling attempts (max) |
|---|---|---|---|---|
| 1M | 3.57 | 23.8 | 21.5 | 1 |
| 5M | 4.08 | 67.5 | 27.2 | 1 |
| 10M | 4.42 | 82.8 | 29.0 | 1 |
| 50M | 15.4 | 112 | 101 | 1 |

**Result and interpretation (measured).** XOR rises from 23.8 to 112 ns per key (4.7x), H10 **supported**; every build succeeded on the first seed. By 50M keys Bloom and cuckoo have slowed by similar factors (4.3x and 4.7x), but XOR slows much earlier: 2.8x already at 5M keys against 1.1x and 1.3x. That fits peeling's larger temporary arrays leaving the cache first (**inferred**). XOR also needs all keys up front and temporary arrays larger than the filter, and any change to the set means rebuilding: at 50M keys adding one key costs a rebuild of about 5.6 s.

# 7. Pitfalls and failure cases

## 7.1 Losing a fingerprint on a full table

Textbook cuckoo pseudocode returns "failure" after the eviction limit while holding the last evicted fingerprint. The new key is by then stored, and some older key's fingerprint is gone: a silent false negative for a key whose insert had succeeded. This was designed against from the start and then demonstrated by switching the rollback off.

<div class="cap tcap">Table 12. False negatives from two misuses (65,536-slot tables, 5 trials each). Left: failed inserts while filling until 1, 10 or 100 inserts had failed (summed). Right: deleting 100,000 never-inserted keys per trial at load 0.9.</div>

| Bits | Failed inserts | False negatives, victim dropped | False negatives, rolled back | Bad deletes tried | Reported success | False negatives |
|---|---|---|---|---|---|---|
| 8 | 555 | 536 | 0 | 500,000 | 13,783 | 13,632 |
| 12 | 555 | 555 | 0 | 500,000 | 896 | 895 |
| 16 | 555 | 553 | 0 | 500,000 | 56 | 56 |

**Measured.** Dropping the victim lost 536, 555 and 553 keys in 555 failures per width; rollback lost none. The count can be below one per failure when an identical fingerprint remains in the same buckets, or when the dropped fingerprint belonged to a key whose insert had itself been reported failed (**inferred**). Deleting keys that were never inserted "succeeds" whenever a fingerprint happens to match, and almost every success removes a real key (13,783 successes, 13,632 false negatives at 8 bits). Wider fingerprints make it rarer, not safe. H8 is **supported**.

## 7.2 Timing in small batches (found during this work)

**Expectation (H9).** Single-lookup timing yields only multiples of 41.7 ns, and p99 falls as the batch grows.

![Figure 5. Median and p99 of batch means against batch size.](../plots/batch.png){width=88%}

<div class="cap tcap">Table 13. The same lookups (10M keys, group B, 50% negative) timed in batches of different size, ns per lookup.</div>

| Batch | Bloom mean | p99 | XOR mean | p99 | Cuckoo mean | p99 |
|---|---|---|---|---|---|---|
| 1 | 23.8 | 83.3 | 87.5 | 125.0 | 25.2 | 83.3 |
| 4 | 25.9 | 41.7 | 40.5 | 52.1 | 27.1 | 41.7 |
| 16 | 25.6 | 33.9 | 28.3 | 36.5 | 27.7 | 36.5 |
| 64 | 25.5 | 29.3 | 25.4 | 28.6 | 27.7 | 33.2 |
| 256 | 25.7 | 31.9 | 24.8 | 27.3 | 27.6 | 31.2 |

**Result (measured).** With one lookup per batch the p50 and p99 are tick multiples (41.7 and 83.3 ns for Bloom). Unexpectedly, XOR's **mean** also depends on batch size: 87.5 ns at batch 1, 40.5 at 4, 28.3 at 16 and 24.8 at 256, while Bloom stays within a few ns. The offset behaves like a fixed cost per timed batch, for XOR only.

**Interpretation.** Averaging hides the tail as H9 said, but not monotonically (Bloom's p99 rises again at 256), so H9 is **partly supported**. The cause of the XOR offset was **not identified**: it did not appear in a separate small harness, and an extra barrier after the first timestamp did not remove it. The first version of this study used batches of 16, which overstated XOR's mean by about 3.5 ns (against batch 256); batches of 64 are now primary, where that difference is 0.6 ns. A cross-filter latency difference of that order should not be read from this data.

## 7.3 Where each technique does not help

- **Early exit** is meant to save work on negatives; on this core Bloom in group B at 1M keys was 3.3x slower at 90% negative than at 0%. The factor is 3.1x at 5M, 2.9x at 10M and 1.4x at 50M, and 1.0x to 4.0x over all groups and sizes (almost none in group C at 50M).
- **Blocking** cannot reach a low target at the textbook size (Table 4).
- **XOR** cannot take a new key.
- **Cuckoo** is larger than Bloom at 3% FPR and slows sharply near its capacity.

# 8. Recommendations

These apply to what was measured: one thread, 1M to 50M random 64-bit keys, this machine.

- **Fixed key set:** use XOR. It was smallest at all three matched FPRs and had the highest lookup throughput, also against the branch-free variants (group B, at least 1.25x).
- **Lowest latency for one lookup at a time in a large set:** blocked Bloom had the lowest median at 50M keys (80 ns against 100 for XOR).
- **Deletes needed:** cuckoo, with the branch-free query for throughput, rollback on failure, and capacity chosen for a load of about 0.9 or less (17.3 M/s inserts at 0.9, 4.98 at 0.95). Delete only what was inserted.
- **Insert-only stream:** blocked Bloom (inserts at 267 to 286 M/s at 1M keys against 69.4 for cuckoo at load 0.5), sized for the largest expected count, since overfilling is silent. Size it from the blocked model or a measurement, not the unblocked formula.

# 9. Hypothesis scorecard

<div class="cap tcap">Table 14. Predictions from <code>docs/HYPOTHESES.md</code> against the results.</div>

| ID | Prediction (short) | Verdict | Evidence |
|---|---|---|---|
| H1 | Space order at matched FPR | Supported (tie in B) | C: 12.30 / 13.68 / 15.66 |
| H2 | Formula overshoot under 1.2x, over 1.3x, over 2x | Partly refuted | 1.04x, 1.17x, 1.63x |
| H3 | XOR flat; cuckoo slower with negatives; Bloom worst at 50% | Refuted except XOR | B, 1M: cuckoo 1.9x faster at 90%; B: Bloom worst at 90% |
| H4 | Bloom 1.5x XOR at 50M | Refuted | Group B: XOR 1.6x to 2.3x faster |
| H5 | Medians within 1.5x; p99 under 2x p50 | Supported | B, 50%: 1.24, 1.20 (all: at most 1.45); p99 1.41x |
| H6 | Inserts 5x slower at 0.95; failures at 0.94 to 0.98 | Supported | 12-bit, 1M slots: 14x; 12 and 16-bit: 0.952 to 0.978 |
| H7 | Delete rate within 1.3x across load | Refuted | 12-bit, 1M slots: 2.0x |
| H8 | Dropped victims and bad deletes cause false negatives | Supported | 12-bit: 555 of 555 failures; 895 of 896 bad deletes |
| H9 | Tick multiples; p99 falls with batch | Partly supported | not monotonic; XOR offset |
| H10 | XOR build cost doubles | Supported | 4.7x |
| H11 | Branch-free queries: flat; 2x; half the gap; faster | Supported except the gap | Group B: 2.4%; 3.2x; 25%; 2.4x |

# 10. Limitations

- One thread only; no concurrency, no GPU.
- No cache-miss, TLB or branch-miss counters; those mechanisms are inferred.
- Latency percentiles are of 64-lookup batch means; single-lookup tails are not resolved, and an XOR-only harness offset of under 1 ns remains.
- No pinning, a busy laptop with heavy swap use, one machine. Keys are uniformly random; no skewed query mix.
- The fingerprint filters share one generic packed accessor for all widths; width-specific code for 8 and 16 bits might be faster.
- Hypotheses rest on file history in this session, not on commits, and use prior knowledge of the filter literature.

# 11. Reproducibility

Sources are in `src/`, tests in `tests/`, scripts in `scripts/`, every timed sample in `data/raw/`, summaries in `data/processed/`, figures in `plots/`. From `Project-A3/`: `scripts/run_all.sh` builds, tests, measures (about 9 minutes), analyzes and writes the PDF and Word files; `scripts/run_all.sh --no-measure` regenerates everything from the saved data. The README maps tables and figures to data.

# Appendix A. AI-use note

- **Tool.** Claude Code (model Claude Sonnet 5.5), on 11 December 2026.
- **AI.** Three filter implementations; correctness checks; space, accuracy, lookup and update measurements; early-exit and cache analysis; static and dynamic comparison; pitfalls, hypotheses and recommendations; report text.
- **Human.** Provided the assignment, a task brief naming specific risks (false negatives, matched comparisons, timer resolution) and the test machine.

# Appendix B. Lookup results for groups A and C

<div class="cap tcap">Table 15. Groups A (FPR about 3%) and C (about 0.095%), as Table 6.</div>

| Group | Keys | Filter | M/s 0% | 50% | 90% | p95 / p99, 0% | 50% | 90% |
|---|---|---|---|---|---|---|---|---|
| A | 1M | Blocked Bloom | 384 | 137 | 96.1 | 19 / 21 | 20 / 23 | 22 / 25 |
| A | 1M | XOR | 482 | 482 | 481 | 20 / 22 | 20 / 21 | 20 / 24 |
| A | 1M | Cuckoo | 154 | 177 | 283 | 23 / 27 | 21 / 25 | 21 / 24 |
| A | 5M | Blocked Bloom | 345 | 124 | 90.4 | 23 / 28 | 24 / 25 | 25 / 27 |
| A | 5M | XOR | 422 | 422 | 423 | 25 / 28 | 25 / 29 | 25 / 27 |
| A | 5M | Cuckoo | 141 | 157 | 245 | 29 / 32 | 26 / 27 | 26 / 31 |
| A | 10M | Blocked Bloom | 333 | 122 | 89.3 | 24 / 27 | 25 / 27 | 27 / 31 |
| A | 10M | XOR | 402 | 407 | 405 | 26 / 31 | 26 / 29 | 26 / 27 |
| A | 10M | Cuckoo | 138 | 153 | 236 | 31 / 35 | 27 / 30 | 27 / 31 |
| A | 50M | Blocked Bloom | 118 | 78.3 | 61.8 | 75 / 80 | 76 / 82 | 78 / 84 |
| A | 50M | XOR | 164 | 161 | 165 | 97 / 102 | 96 / 102 | 99 / 105 |
| A | 50M | Cuckoo | 87.7 | 90.6 | 112 | 109 / 117 | 99 / 105 | 104 / 110 |
| C | 1M | Blocked Bloom | 233 | 112 | 94.0 | 21 / 23 | 23 / 27 | 24 / 26 |
| C | 1M | XOR | 454 | 453 | 449 | 23 / 27 | 23 / 27 | 23 / 27 |
| C | 1M | Cuckoo | 146 | 169 | 273 | 26 / 29 | 24 / 27 | 24 / 25 |
| C | 5M | Blocked Bloom | 205 | 104 | 89.4 | 25 / 29 | 26 / 27 | 27 / 29 |
| C | 5M | XOR | 408 | 407 | 406 | 26 / 28 | 26 / 29 | 26 / 27 |
| C | 5M | Cuckoo | 135 | 155 | 243 | 31 / 32 | 27 / 33 | 27 / 29 |
| C | 10M | Blocked Bloom | 149 | 87.1 | 77.7 | 35 / 38 | 36 / 39 | 37 / 40 |
| C | 10M | XOR | 332 | 334 | 334 | 33 / 35 | 33 / 36 | 33 / 35 |
| C | 10M | Cuckoo | 123 | 138 | 213 | 39 / 45 | 36 / 41 | 36 / 40 |
| C | 50M | Blocked Bloom | 60.2 | 49.5 | 58.4 | 104 / 109 | 104 / 109 | 105 / 109 |
| C | 50M | XOR | 109 | 109 | 110 | 124 / 128 | 124 / 128 | 124 / 128 |
| C | 50M | Cuckoo | 77.6 | 78.2 | 91.9 | 135 / 145 | 117 / 122 | 120 / 125 |
