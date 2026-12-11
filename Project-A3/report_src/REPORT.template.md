<div class="title">Membership Filters on an Apple M5 Max</div>
<div class="subtitle">ECSE 4320/6320 Advanced Computer Systems, Track A Project A3</div>
<div class="date">December 11, 2026</div>
<div class="date">Tiffany Cheng</div>

# Summary

A blocked Bloom filter, an XOR filter and a cuckoo filter were written in C and compared on one core. All results come from one run of the final code on 11 December 2026 ({{run_start}} to {{run_end}}).

- **Space (measured).** At an FPR near 0.095% XOR needs {{bpe_xor_C}} bits per key, cuckoo {{bpe_cuckoo_C}} and blocked Bloom {{bpe_bloom_C}}. Near 3% blocked Bloom ({{bpe_bloom_A}}) beats cuckoo ({{bpe_cuckoo_A}}).
- **Lookups (measured).** XOR had the highest throughput in every matched configuration and changes by at most {{xor_spread_all}} with the share of negative lookups. In group B at 1M keys, blocked Bloom slows {{bl_neg_loss}}x from 0% to 90% negative while cuckoo speeds up {{ck_neg_gain}}x. Across all groups and sizes these factors range from {{bl_all_lo}}x to {{bl_all_hi}}x (Bloom) and {{ck_all_lo}}x to {{ck_all_hi}}x (cuckoo), smallest at 50M keys. In group B, removing the early exit makes both flat.
- **Updates (measured).** Cuckoo inserts (12-bit) are {{ins_drop}}x slower at load 0.95 than at 0.50 with 1M slots, {{ins_drop_big}}x with 16M. Blocked Bloom never refuses an insert, but its FPR goes from {{bf_fpr_100}} to {{bf_fpr_200}} at twice the design size.
- **Pitfalls (measured).** A cuckoo filter that drops the last evicted fingerprint on a failed insert gets false negatives; so does deleting a key that was never inserted. Timing one lookup at a time gave XOR a mean {{xor_b1_ratio}} times its long-batch value.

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
| Host state | Not idle: desktop applications and AI coding sessions stayed open, about {{swap_gb}} GB of swap in use, 1-minute load {{load_lo}} to {{load_hi}}; no thermal pressure in {{rows}} raw rows |

**Keys.** Key number i is a bijective 64-bit mix of i. Stored keys use i from 0 to n - 1 and negatives use a disjoint range above 2^40, so no negative can be in the set.

**Throughput** loops over 2 million pre-generated lookups (positives uniform over the stored keys), so the core overlaps many lookups. **Latency** places a full barrier (`dsb ish; isb`) after every lookup so that none overlap. The clock ticks every 41.7 ns, longer than a lookup, so lookups are timed in batches of 64. A percentile here is therefore **a percentile of the mean latency over 64 consecutive serialized lookups**: it shows slow stretches, not the single slowest lookup, which this method cannot resolve. Values include about {{overhead}} ns of loop, hash and barrier cost (measured with the same loop and no filter access). Batches of 16 are in `data/processed/lookup.csv` (see Section 7 for why they are not primary).

**Matched comparison.** Fingerprint filters reach only discrete FPRs. Three groups were formed from widths whose FPRs nearly coincide, and the Bloom filter's bits per key and k were calibrated by search to the same FPR: group A about 3%, B about 0.76%, C about 0.095% (within {{spread_A}}, {{spread_B}} and {{spread_C}}). So 0.1% is covered closely (group C), 1% only by 0.76% and 5% only by 3%. **The nominal targets cannot all be matched.** XOR keeps a w-bit fingerprint in each slot, and a key that was never stored is wrongly accepted when the three slots it reads combine to its own fingerprint, a chance of about 1 in 2^w. Since w is a whole number, each extra bit halves the FPR: 6.25% at 4 bits ({{xor4_fpr}} measured), 3.13% at 5, 1.56% at 6, 0.78% at 7. The targets 5% and 1% fall between those steps. Cuckoo reaches in-between values only by lowering its load, which costs space. Only Bloom can be set to any target.

# 2. Implementation and correctness

<div class="cap tcap">Table 2. The three filters. All are written for this project.</div>

| Filter | Design | Operations |
|---|---|---|
| Blocked Bloom | One block of 512 bits (256 and 1024 for the block study) per key; k bit positions from multiply-shift hashes; returns on the first clear bit | insert, query |
| XOR | Three segments, 1.23 slots per key, packed w-bit fingerprints; peeling construction with new seeds on failure | build once over distinct keys, query |
| Cuckoo | Buckets of four packed f-bit fingerprints, 0 = empty; alternate bucket (H(fp) - i) mod m, so any bucket count works; at most 500 evictions; returns after the first matching bucket | insert, query, delete |

**Invariants.** No false negatives for any stored key. A failed cuckoo insert **undoes its eviction chain**, leaving the table bit for bit as before, so no stored fingerprint is lost. `cuckoo_delete` may only be called for keys that were inserted. XOR construction fails cleanly on duplicate keys.

**Checks** ({{tests}} passed, also under AddressSanitizer and UBSan). Every stored key is queried for all filters, widths and sizes from 1 key up; cuckoo tables are filled, half deleted, refilled and emptied; 200,000 random operations are compared with an exact reference; failed inserts are compared byte for byte; packed fields are tested at widths 1 to 16, and the four-lane match on 20,000 random buckets per width, weighted toward near-miss values; the deliberately unsafe insert is shown to be caught. The benchmark also verifies positives, and the analysis stops if any correctly used filter ever returned a false negative.

# 3. Space and accuracy

**Expectation (H1, H2).** In groups B and C: XOR smallest, then cuckoo, then Bloom; in group A Bloom beats cuckoo. Sizing a 512-bit blocked filter with the unblocked formula overshoots by under 1.2x at 5%, over 1.3x at 1% and over 2x at 0.1%.

![Figure 1. False positive rate against bits per entry, 1M keys. Left: the three filters (fingerprint widths 4 to 16; cuckoo at load 0.95 unless marked). Right: Bloom block size at equal bits and k.](../plots/space.png){width=100%}

{{table:groups}}

**Result (measured).** Measured FPR agrees with the model within {{model_dev}} in all {{model_n}} configurations with at least 1,000 false positives. XOR is smallest at every matched FPR. In group B cuckoo and Bloom tie ({{bpe_cuckoo_B}} and {{bpe_bloom_B}} bits); in group C Bloom needs clearly more. 16-bit XOR reaches {{xor16_fpr}} at {{xor16_bpe}} bits.

**Interpretation.** XOR pays 1.23 slots per key and nothing else per probe. Cuckoo pays 1/0.95 and a 2f-bit penalty because a query compares eight slots, so it needs about three more fingerprint bits than XOR for the same FPR; at low precision that overhead outweighs its advantage over Bloom. Block loads in a blocked filter vary, and overfull blocks dominate the FPR once the target is small, so the curve bends away from the unblocked one (right panel). H1 is **supported** (with the tie in group B).

{{table:textbook}}

**Result and interpretation (measured).** With 512-bit blocks the formula overshoots by {{tb_512_5%}}x, {{tb_512_1%}}x and {{tb_512_0.1%}}x; reaching 0.1% takes {{cal_extra_0.1%}} more bits than the formula says. H2 is **partly refuted**: the direction is right but the 512-bit penalty is smaller than predicted at 1% and 0.1%; the predicted size of penalty appears only with 256-bit blocks.

{{table:width}}

**Fingerprint width (measured).** Each extra four bits costs about 4.2 bits per entry (cuckoo) or 4.9 (XOR) and divides FPR by about 16. At 1M keys width barely affects speed. At 10M keys wider fingerprints are slower (XOR {{w_xor_8_10}} to {{w_xor_16_10}} M/s) as the table grows past the 16 MB L2 (**inferred** from the sizes). Cuckoo below 8 bits loses inserts at load 0.95 ({{ck6_fail}} failures at 6 bits, {{ck7_fail}} at 7, in 3 million inserts).

# 4. Lookup throughput and tail latency

**Expectation (H3, H4, H5).** XOR is flat across negative share; cuckoo is at least 15% slower at 90% negative than at 0%; Bloom is slowest at 50%. At 50M keys Bloom has at least 1.5x XOR's throughput. Serialized medians of XOR and cuckoo are within 1.5x of Bloom's, and p99 is under 2x p50.

![Figure 2. Throughput against negative-lookup share for the three matched groups and four set sizes. Bands: interquartile range.](../plots/lookup.png){width=80%}

{{table:lookup}}

![Figure 3. Serialized latency, group B: median and p99 of 64-lookup batch means. The vertical scales differ.](../plots/latency.png){width=100%}

**Result (measured).** XOR varies by at most {{xor_spread_all}} with negative share and is at least {{xor_min_lead}}x faster than both others in every matched case. In group B at 1M keys Bloom falls from {{m_bloom_1_0}} to {{m_bloom_1_90}} M/s as negatives rise, while cuckoo rises from {{m_cuckoo_1_0}} to {{m_cuckoo_1_90}}. At 50M keys XOR is {{x_over_bl_50_lo}}x to {{x_over_bl_50_hi}}x faster than Bloom in group B ({{xb_all_lo}}x to {{xb_all_hi}}x over all groups). Bloom is slowest at 90% negative everywhere except group C at 50M, where it is slowest at 50%. Serialized latency tells a different story: at 50M keys (group B, 50% negative) Bloom's median is {{p50_bloom_50_50}} ns against {{p50_xor_50_50}} for XOR and {{p50_cuckoo_50_50}} for cuckoo (ratios {{lat_ratio_xor}} and {{lat_ratio_ck}}). No configuration has p99 above {{p99_over_p50}}x its median.

**Interpretation.** H3 is **refuted** for cuckoo and Bloom, H4 is **refuted**, H5 is **supported**. Bloom and cuckoo branch on data just loaded, and each mispredicted branch would discard work on the following lookups; XOR is straight-line code (**inferred**; no branch counters). H11 tests this.

## Does the early exit explain it? (H11)

**Expectation.** Branch-free Bloom and cuckoo change by less than 10% across negative share; at 1M keys and 90% negative branch-free Bloom is at least 2x faster; at 50M it closes at least half of the gap to XOR; branch-free cuckoo is faster at 0% negative.

{{table:flat}}

**Result (measured).** Both branch-free queries vary by at most {{flat_spread}}. Bloom gains {{bflat_gain_1}}x at 90% negative and 1M keys, although it executes {{ins_bloomflat_1_90}} instructions instead of {{ins_bloom_1_90}}: cycles drop from {{cyc_bloom_1_90}} to {{cyc_bloomflat_1_90}}. Cuckoo gains {{ckflat_gain_0}}x at 0% negative. At 50M keys branch-free Bloom closes only {{gap_closed}} of the gap to XOR.

**Interpretation.** The dependence on negative share comes from the early exit: **supported** by changing only that. The likely mechanism (**inferred**) is misprediction: an early-exit Bloom negative stops at an unpredictable probe, so more negatives mean more mispredictions. A cuckoo negative always falls through both tests, which is predictable, whereas a positive may match in either bucket. The remaining gap at 50M is not branches; XOR runs about half the instructions of branch-free Bloom, so more of its lookups fit in the core's window while waiting on memory (**hypothesis**). H11 is **supported** except the 50M prediction, which is **refuted**.

## Cache behaviour

**Lines per lookup (from the code, not counted).** Lines are 128 B. A Bloom lookup reads one 64 B block, always inside one line. XOR reads three slots in three different segments, so three lines. Cuckoo reads one bucket and, unless it matches there, a second: one or two lines for a stored key, two for a negative, and always two when branch-free. A read that crosses a line boundary adds a line, in about 2% of XOR reads and 5% of cuckoo bucket reads (calculated from the 4 and 8 byte loads).

**Size against cache.** Group B filters take {{size_lo_1}} to {{size_hi_1}} MB at 1M keys, {{size_lo_10}} to {{size_hi_10}} MB at 10M and {{size_lo_50}} to {{size_hi_50}} MB at 50M. All exceed the 128 KB L1; the 16 MB L2 can nominally hold them up to 10M, although the query keys (16 MB per throughput sample, 8 MB per latency sample) compete for it. The large rise in serialized latency comes at 50M ({{p50_bloom_10_50}} to {{p50_bloom_50_50}} ns for Bloom), where most probes presumably go to memory (**inferred**).

**Why the rankings differ (inferred; no miss counters).** One serialized lookup waits for its slowest load. Bloom has one line to wait for; XOR waits for the slowest of three parallel misses, and early-exit cuckoo may add a second. That favours Bloom despite XOR's smaller table. In the throughput loop the loads of different lookups overlap, so what matters is how many lookups are in flight. At 50M keys the serialized median divided by the time per lookup in the throughput loop is about {{overlap_xor}} for XOR, {{overlap_cuckoo}} for cuckoo and {{overlap_bloom}} for Bloom. This is an indication of overlap, not a measured concurrency (the two loops differ), and it fits XOR's branch-free code overlapping best.

# 5. Dynamic filters under load

**Expectation (H6, H7).** Cuckoo insert throughput at load 0.95 is at least 5x lower than at 0.50; first failures happen between 0.94 and 0.98 for 12 and 16 bits, earlier for 8 bits in large tables; delete throughput varies by less than 1.3x with load.

![Figure 4. Cuckoo insert and delete throughput, evictions and failed inserts against load factor.](../plots/dynamic.png){width=88%}

{{table:dyn}}

{{table:maxload}}

**Result (measured).** At 1M slots inserts fall from {{ins_s20}} M/s at load 0.2 to {{ins_s50}} at 0.5, {{ins_s90}} at 0.9 and {{ins_s95}} at 0.95, following the mean evictions per insert ({{kick_s50}}, {{kick_s90}} and {{kick_s95}} at 0.5, 0.9 and 0.95). At 0.97 a share of inserts fail ({{fail97_8}}, {{fail97_12}} and {{fail97_16}} for 8, 12 and 16 bits at 16M slots). First failures for 12 and 16 bits lie between {{ml_lo}} and {{ml_hi}}; the mean falls as tables grow, and 8-bit is slightly lowest at 16M slots ({{ml_16777216_8}} against {{ml_16777216_12}}). Deletes fall {{del_drop}}x from load 0.2 to 0.95. The 50M-key lookup builds at load 0.95 met {{fail_50_A}} failed inserts (group A) and {{fail_50_C}} (group C); those keys were excluded from the positive queries. Deleting a key does not guarantee that it can be inserted again: across the delete-and-reinsert windows, {{reinsert_lost}} reinserts failed, all at loads 0.96 and 0.97, and each was reported to the caller.

Eviction-chain length is the cuckoo filter's measure of crowding; cluster-length statistics apply to quotient filters, which were not built.

**Interpretation.** H6 is **supported**. H7 is **refuted**: delete does not evict, but at low load the fingerprint is usually in the first slot of the first bucket and the scan is predictable, while at high load its position is effectively random (**inferred**). The shrinking first-failure load means a fixed target of 0.95 leaves little margin for large tables.

{{table:bloomfill}}

**Blocked Bloom (measured).** Insert rate changes little with fill ({{bf_ins_small}} M/s at 1M, {{bf_ins_big}} at 16M) and nothing ever fails. The cost shows up as accuracy: FPR is {{bf_fpr_100}} at the design size, {{bf_fpr_125}} at 1.25x and {{bf_fpr_200}} at 2x. There is no delete.

# 6. Static against dynamic: build cost

**Expectation (H10).** XOR construction per key at least doubles from 1M to 50M keys.

{{table:build}}

**Result and interpretation (measured).** XOR rises from {{build_xor_1}} to {{build_xor_50}} ns per key ({{xor_build_growth}}x), H10 **supported**; every build succeeded on the first seed. By 50M keys Bloom and cuckoo have slowed by similar factors ({{grow50_bloom}}x and {{grow50_cuckoo}}x), but XOR slows much earlier: {{grow5_xor}}x already at 5M keys against {{grow5_bloom}}x and {{grow5_cuckoo}}x. That fits peeling's larger temporary arrays leaving the cache first (**inferred**). XOR also needs all keys up front and temporary arrays larger than the filter, and any change to the set means rebuilding: at 50M keys adding one key costs a rebuild of about {{xor_rebuild_s}} s.

# 7. Pitfalls and failure cases

## 7.1 Losing a fingerprint on a full table

Textbook cuckoo pseudocode returns "failure" after the eviction limit while holding the last evicted fingerprint. The new key is by then stored, and some older key's fingerprint is gone: a silent false negative for a key whose insert had succeeded. This was designed against from the start and then demonstrated by switching the rollback off.

{{table:pitfall}}

**Measured.** Dropping the victim lost {{drop_8}}, {{drop_12}} and {{drop_16}} keys in {{drop_fails_8}} failures per width; rollback lost none. The count can be below one per failure when an identical fingerprint remains in the same buckets, or when the dropped fingerprint belonged to a key whose insert had itself been reported failed (**inferred**). Deleting keys that were never inserted "succeeds" whenever a fingerprint happens to match, and almost every success removes a real key ({{bd_removed_8}} successes, {{bd_fn_8}} false negatives at 8 bits). Wider fingerprints make it rarer, not safe. H8 is **supported**.

## 7.2 Timing in small batches (found during this work)

**Expectation (H9).** Single-lookup timing yields only multiples of 41.7 ns, and p99 falls as the batch grows.

![Figure 5. Median and p99 of batch means against batch size.](../plots/batch.png){width=88%}

{{table:batch}}

**Result (measured).** With one lookup per batch the p50 and p99 are tick multiples ({{bt_bloom_1_p50}} and {{bt_bloom_1_p99}} ns for Bloom). Unexpectedly, XOR's **mean** also depends on batch size: {{bt_xor_1_mean}} ns at batch 1, {{bt_xor_4_mean}} at 4, {{bt_xor_16_mean}} at 16 and {{bt_xor_256_mean}} at 256, while Bloom stays within a few ns. The offset behaves like a fixed cost per timed batch, for XOR only.

**Interpretation.** Averaging hides the tail as H9 said, but not monotonically (Bloom's p99 rises again at 256), so H9 is **partly supported**. The cause of the XOR offset was **not identified**: it did not appear in a separate small harness, and an extra barrier after the first timestamp did not remove it. The first version of this study used batches of 16, which overstated XOR's mean by about {{xor_b16_off}} ns (against batch 256); batches of 64 are now primary, where that difference is {{xor_b64_off}} ns. A cross-filter latency difference of that order should not be read from this data.

## 7.3 Where each technique does not help

- **Early exit** is meant to save work on negatives; on this core Bloom in group B at 1M keys was {{bl_neg_loss}}x slower at 90% negative than at 0%. The factor is {{bl_B_5}}x at 5M, {{bl_B_10}}x at 10M and {{bl_B_50}}x at 50M, and {{bl_all_lo}}x to {{bl_all_hi}}x over all groups and sizes (almost none in group C at 50M).
- **Blocking** cannot reach a low target at the textbook size (Table 4).
- **XOR** cannot take a new key.
- **Cuckoo** is larger than Bloom at 3% FPR and slows sharply near its capacity.

# 8. Recommendations

These apply to what was measured: one thread, 1M to 50M random 64-bit keys, this machine.

- **Fixed key set:** use XOR. It was smallest at all three matched FPRs and had the highest lookup throughput, also against the branch-free variants (group B, at least {{xor_flat_lead}}x).
- **Lowest latency for one lookup at a time in a large set:** blocked Bloom had the lowest median at 50M keys ({{p50_bloom_50_50}} ns against {{p50_xor_50_50}} for XOR).
- **Deletes needed:** cuckoo, with the branch-free query for throughput, rollback on failure, and capacity chosen for a load of about 0.9 or less ({{ins_s90}} M/s inserts at 0.9, {{ins_s95}} at 0.95). Delete only what was inserted.
- **Insert-only stream:** blocked Bloom (inserts at {{bf_ins_small}} M/s at 1M keys against {{ins_s50}} for cuckoo at load 0.5), sized for the largest expected count, since overfilling is silent. Size it from the blocked model or a measurement, not the unblocked formula.

# 9. Hypothesis scorecard

<div class="cap tcap">Table 14. Predictions from <code>docs/HYPOTHESES.md</code> against the results.</div>

| ID | Prediction (short) | Verdict | Evidence |
|---|---|---|---|
| H1 | Space order at matched FPR | Supported (tie in B) | C: {{bpe_xor_C}} / {{bpe_cuckoo_C}} / {{bpe_bloom_C}} |
| H2 | Formula overshoot under 1.2x, over 1.3x, over 2x | Partly refuted | {{tb_512_5%}}x, {{tb_512_1%}}x, {{tb_512_0.1%}}x |
| H3 | XOR flat; cuckoo slower with negatives; Bloom worst at 50% | Refuted except XOR | B, 1M: cuckoo {{ck_neg_gain}}x faster at 90%; B: Bloom worst at 90% |
| H4 | Bloom 1.5x XOR at 50M | Refuted | Group B: XOR {{x_over_bl_50_lo}}x to {{x_over_bl_50_hi}}x faster |
| H5 | Medians within 1.5x; p99 under 2x p50 | Supported | B, 50%: {{lat_ratio_xor}}, {{lat_ratio_ck}} (all: at most {{lat_ratio_all}}); p99 {{p99_over_p50}}x |
| H6 | Inserts 5x slower at 0.95; failures at 0.94 to 0.98 | Supported | 12-bit, 1M slots: {{ins_drop}}x; 12 and 16-bit: {{ml_lo}} to {{ml_hi}} |
| H7 | Delete rate within 1.3x across load | Refuted | 12-bit, 1M slots: {{del_drop}}x |
| H8 | Dropped victims and bad deletes cause false negatives | Supported | 12-bit: {{drop_12}} of {{drop_fails_12}} failures; {{bd_fn_12}} of {{bd_removed_12}} bad deletes |
| H9 | Tick multiples; p99 falls with batch | Partly supported | not monotonic; XOR offset |
| H10 | XOR build cost doubles | Supported | {{xor_build_growth}}x |
| H11 | Branch-free queries: flat; 2x; half the gap; faster | Supported except the gap | Group B: {{flat_spread}}; {{bflat_gain_1}}x; {{gap_closed}}; {{ckflat_gain_0}}x |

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

{{table:latAC}}
