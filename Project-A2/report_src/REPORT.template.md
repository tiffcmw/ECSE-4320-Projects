<div class="title">Dense and Sparse Matrix Multiplication on an Apple M5 Max</div>
<div class="subtitle">ECSE 4320/6320 Advanced Computer Systems, Track A Project A2</div>
<div class="date">December 11, 2026</div>
<div class="date">Tiffany Cheng</div>

# Summary

A packed, blocked dense GEMM and a CSR times dense kernel were written in C with NEON and a thread pool, and compared on one machine in single precision. All results come from one run of the final code on 11 December 2026 ({{run_start}} to {{run_end}}).

- **Baselines (measured).** One thread of NEON dense GEMM reaches {{dense_simd_gf}} GFLOP/s, {{d_peak_frac}} of the measured FMA peak, and is {{dense_simd}}x faster than the scalar kernel. With 18 threads the combined speedup is {{dense_both}}x.
- **Break-even (measured).** For 2048 x 2048 and one thread, CSR is faster than dense below {{be_2048_2048_256_1}} density at k = 256, {{be_2048_2048_2048_1}} at k = 2048 and {{be_2048_2048_1_1}} at k = 1. The value is close to the ratio of the two kernels' FLOP rates.
- **Memory behavior (measured).** With uniformly random columns the CSR kernel loses a factor of {{uni_drop}} as B grows from 64 KB to 128 MB; with banded columns it does not slow down at all.
- **Pitfall (measured).** At 1% density and k = 1 the CSR product is {{ai_kernel_x}}x faster than dense, but converting the matrix first makes a single product {{ai_loss_x}}x slower than dense.
- **Failure cases (measured).** 18 threads are {{small_dense_16}}x slower than one on a 16 x 16 product, equal-row partitioning loses a factor of {{st_skew_x}} on skewed rows, and a NEON SpMV gains almost nothing.

Statements are marked as **measured** (read from saved data), **inferred** (a mechanism that fits the data but was not observed directly) or **hypothesis** (an untested explanation). Predictions H1 to H10 were written to `docs/HYPOTHESES.md` before any code for this project was run; H2b was added after the first full run and before the matched-block run it predicts.

# 1. Setup and method

<div class="cap tcap">Table 1. Hardware, software and run conditions (captured in <code>data/env/</code>).</div>

| Item | Value |
|---|---|
| Machine | MacBook Pro (Mac17,6), Apple M5 Max, 36 GB unified memory |
| Cores | 6 "Super" (L1D 128 KB, L2 16 MB shared by 6) and 12 "Performance" (L1D 64 KB, L2 8 MB shared by 6); 128 B lines, 16 KB pages |
| SMT | None: 18 physical and 18 logical CPUs |
| OS | macOS 27.0.1 (build 26A434), bare metal |
| Compiler and flags | Apple clang 21.0.0; `-std=c11 -O3 -mcpu=native`; scalar kernels add `-fno-vectorize -fno-slp-vectorize` |
| Reference library | Accelerate `cblas_sgemm` with `VECLIB_MAXIMUM_THREADS=1`, for validation and context only |
| Power and frequency | AC power, `powermode 0`; no governor or fixed frequency exists on macOS; clock is read from cycle counters |
| Pinning | Not available. All threads request QoS user-interactive, which is a scheduling hint; placement is observed, never set |
| Repetitions | 3 shuffled rounds of 3 samples after a warm-up (the 4096 i-k-j runs: 3 rounds of 1); each sample is at least 3 ms |
| Host state | Not idle: desktop applications and AI coding sessions stayed open, with about {{swap_gb}} GB of swap in use; 1-minute load between {{load_lo}} and {{load_hi}}, the benchmark's own threads included |

**Method.** Timing uses `mach_absolute_time`; matrix generation and conversion of inputs are outside the timed region. Tables report medians and plot bands are interquartile ranges. Per-thread instructions, cycles and core type come from `thread_selfcounts`, a private Darwin interface used as in Project A1; no cache-miss counters are available. Thermal pressure was nonzero in {{thermal_rows}} of {{rows}} rows. Every benchmark process held a machine-wide lock so that it did not run at the same time as other measurement work on this laptop.

**Matrices.** Values are uniform in [0.5, 1.5). "Density d" places round(d m n) nonzeros spread evenly over the rows, in distinct random columns (uniform), in a window around the diagonal twice the row length (banded), as 8 x 8 blocks, or with row lengths falling as a power law with the long rows adjacent (skewed). Seeds are fixed.

# 2. Kernels and correctness

<div class="cap tcap">Table 2. The kernels. All are written for this project.</div>

| Kernel | Design |
|---|---|
| Dense, NEON | B packed once into 16-column panels; row blocks of A packed; 6 x 16 FMA micro-kernel; blocks kc = 256, mc = 192 |
| Dense, scalar | Same structure with a 4 x 4 micro-kernel, vectorization disabled |
| Dense, k = 1 | Matrix-vector product, eight vector (or scalar) accumulators |
| CSR x dense, NEON | Row-major B and C; for each row of A, a tile of 32 columns of C is accumulated in 8 registers over all nonzeros |
| CSR x dense, scalar | Same loop structure with 8 scalar accumulators |
| CSR SpMV (k = 1) | Scalar, four accumulators; plus a NEON variant used as a checkpoint (Section 9) |
| Conversion | Count nonzeros per row, prefix sum, fill; serial or parallel |
| Threading | Persistent pthread workers; dense: row blocks taken dynamically; sparse: 16 chunks per thread of equal nonzeros taken dynamically |

**Checks** ({{tests}} checks passed, `data/env/test_kernels.log`). Every kernel, tile width, schedule and thread count (1, 3, 18) is compared element by element with a double-precision triple loop, within the bound (n + 8) x eps x (|A||B|), on fixed and random shapes including 1 x 1, edge tiles, empty matrices and 100% density; the output buffer is filled with NaN first. Accelerate must pass the same comparison. CSR invariants are checked and dense-to-CSR conversion must reproduce the generator exactly. The checker is shown to reject one perturbed element. The same suite passes under AddressSanitizer with UBSan and under ThreadSanitizer. During the benchmarks, all kernels that multiplied the same operands ({{groups}} operand sets) agreed on the sum of the result.

# 3. SIMD and threading

**Expectation (H1, H2).** NEON gives 3x to 4.5x for dense, 2x to 3.5x for CSR with k = 256, at most 1.2x for SpMV. Dense scales 10x to 15x on 18 threads; equal static splitting is at least 20% slower than dynamic scheduling; SIMD and threads nearly multiply for dense and less so for memory-bound sparse cases. **H2b**, for matched block sizes: the two schedules are within 5% with one block per thread, dynamic is at least 10% faster with six, and 18-row blocks are slower than 108-row blocks under either.

![Figure 1. Speedup over one scalar thread. The cross is NEON (SpMV: scalar) with rows split equally among 18 threads.](../plots/speedup.png){width=100%}

{{table:speedup}}

{{table:sched}}

**Result (measured).** SIMD alone gives {{dense_simd}}x for dense, {{sp_small_simd}}x and {{sp_big_simd}}x for the two CSR cases and {{spmv_simd}}x for SpMV. Threads alone give {{dense_thr}}x for dense. Combined dense speedup is {{dense_both}}x, {{dense_frac}} of the product of the two; the larger CSR case reaches only {{sp_big_frac}} of the product. SpMV peaks at {{spmv_best_t}} threads ({{spmv_best_gf}} GFLOP/s) and falls to {{spmv_18_gf}} at 18. Equal static splitting of the dense case gave {{dense_static_gf}} GFLOP/s against {{dense_dyn_gf}} for dynamic scheduling.

**Matched block size (measured).** The comparison above changes two things at once: static splitting uses one block of 114 rows per thread, dynamic scheduling uses blocks of 18. Table 4 varies them separately. With 108 or 54 rows per block, static and dynamic are equal ({{mb_108_x}}x and {{mb_54_x}}x). With 18-row blocks dynamic is {{mb_18_x}}x faster ({{mb_18_dynamic}} against {{mb_18_rows}} GFLOP/s). Going from 108 to 18 rows raises total cycles by {{mb_cyc_rows}} (static) and {{mb_cyc_dynamic}} (dynamic) for the same work.

**Interpretation.** H1 is **supported**. H2 is **partly refuted**: scaling and the SIMD-times-threads behavior match, but static splitting is nowhere 20% slower. It matches dynamic when blocks are large, and loses {{mb_18_x}}x only when both use small blocks. H2b is **supported** for the two schedule claims and **partly supported** for block size: small blocks cost cycles under both schedules, plausibly because each block reads the whole packed B again (**inferred**), but only the static schedule loses throughput. Dynamic keeps more cores busy ({{mb_busy_dynamic}} against {{mb_busy_rows}} on average at 18 rows), which makes up the cost, consistent with balancing cores of unequal speed: 18 cores reach {{peak18}} GFLOP/s of FMA although the 6 Super cores alone reach {{peak6}} (**inferred**). The matched runs use m = 1944 so that blocks divide evenly. They do not explain why default dynamic scheduling at m = 2048 reaches only {{dense_dyn_gf}} GFLOP/s, below the {{mb_18_dynamic}} it reaches at m = 1944 with the same block size; The saved counters split that gap (**measured**): per row of A, the m = 2048 run used {{dd_cyc}} more cycles, it kept {{dd_busy}} fewer cores busy, and its clock was {{dd_ghz}} lower. Why is **not known**; uneven division of the 114 blocks is one untested possibility (**hypothesis**). SpMV at this size lasts about 0.1 to 0.5 ms, close to the cost of waking the pool (Section 9), which is the likely reason it gets worse beyond 8 threads (**inferred**).

# 4. Density break-even

**Expectation (H3).** At m = n = k = 2048 and one thread, break-even lies between 15% and 35%; for k = 1 between 20% and 50%; 18 threads move it by less than 1.5x.

![Figure 2. Time per multiply against density, 2048 x 2048 A. Dashed line: interpolated break-even.](../plots/breakeven.png){width=100%}

{{table:breakeven}}

**Result (measured).** Dense time does not depend on the density of A (spread {{dense_ctl}}% over 0.1% to 100%), while one-thread CSR time rises roughly in proportion to the nonzeros. One-thread break-even is {{be_2048_2048_2048_1}} at k = 2048 and {{be_2048_2048_1_1}} at k = 1. The rectangular cases give {{be_8192_2048_256_1}} (8192 x 2048) and {{be_2048_8192_256_1}} (2048 x 8192) at k = 256. With 18 threads it moves to {{be_2048_2048_2048_18}} at k = 2048 and {{be_2048_2048_1_18}} at k = 1.

**Interpretation.** CSR does d times the arithmetic of dense but at a lower rate per useful FLOP: it reloads a value and a column index for each nonzero and cannot use the 6 x 16 register tile. Setting d / sparse rate = 1 / dense rate gives a break-even near the rate ratio in Table 5 (**inferred** model; at one thread it is within {{be_model_pts}} points in all eight cases). The {{be_2048_2048_16_1}} at k = 16 reflects this dense kernel more than the format: it reaches only {{be_2048_2048_16_dense_gf}} GFLOP/s there, probably because each packed element of A is used just 16 times (**inferred**). H3 is **supported** for one thread and **refuted** for 18. At k = 2048 CSR gained less from threads than dense did (**inferred** from the lower break-even). At k = 1 and 16 both kernels take about 0.1 to 0.3 ms, largely thread wake-up, so those 18-thread values say little about the formats; the k = 1 value changed severalfold between two runs of the same kernels.

# 5. Working-set transitions

**Expectation (H4).** Blocked dense GEMM keeps at least 70% of its best rate from n = 128 to 4096. CSR with random columns loses at least 2x once B exceeds the L2 cache.

![Figure 3. Throughput against problem size.](../plots/wset.png){width=100%}

{{table:wset}}

**Result (measured).** One-thread dense GEMM rises from {{d_32}} GFLOP/s at n = 32 to {{d_best}}, and stays at or above {{d_min_frac}} of the best from n = 128 up. CSR with uniform columns falls from {{ws_uniform_256}} to {{ws_uniform_524288}} GFLOP/s; the banded matrix stays between {{band_lo}} and {{band_hi}}. Cycles per nonzero go from {{cyc_uniform_256}} to {{cyc_uniform_524288}} for uniform columns at an unchanged instruction count. On 18 threads the uniform case peaks at {{uni18_best}} GFLOP/s (B = {{uni18_best_mb}} MB) and drops to {{uni18_last}}, while banded reaches {{band18_last}}.

**Interpretation.** H4 is **supported**. Dense GEMM does many FLOPs per byte, so packing keeps it compute-bound at every size. For CSR the matrix itself is streamed in order in both cases; what differs is the order of accesses to B. Banded rows reuse nearby rows of B that are still cached, whereas uniform rows touch two random 128 B lines per nonzero, and the added cycles are waits for those lines (**inferred**; no miss counters). The uniform curve starts falling already past L1D, as expected for random access. At small sizes 18 threads are slower than one because each call wakes the pool.

Accelerate runs at {{blas_lo}} to {{blas_hi}} GFLOP/s on one thread from n = 192 up, {{blas_x}}x this kernel and above the NEON peak of a core. It probably uses the matrix unit (SME) of the chip (**inferred**), which this project does not.

# 6. Roofline

**Expectation (H9).** Large dense GEMM reaches at least 60% of the one-core NEON peak. Large sparse cases land between the bounds given by best-case and worst-case arithmetic intensity times DRAM bandwidth.

{{table:peaks}}

Arithmetic intensity counts compulsory traffic: dense, 2mnk FLOP over 4(mn + nk + mk) bytes; CSR, 2 nnz k FLOP over 8 nnz (value and index) + 8(m + 1) (row pointers) + 4mk (C) + B, where B is counted once (best) or as 4k bytes for every nonzero (worst). The memory roof is the higher of the read and triad rates: a single read stream was slower than three triad streams.

![Figure 4. Roofline for one and 18 threads.](../plots/roofline.png){width=100%}

{{table:roofline}}

**Result (measured).** Dense GEMM sits just under the compute roof ({{rl_dense_1}} of {{peak1}} GFLOP/s on one thread). The large uniform CSR case reaches {{rl_uni_1}} GFLOP/s, far below even its worst-case roof of {{rl_uni_1_lo}}; at worst-case intensity this is only {{uni_gbps}} GB/s of traffic. The banded case reaches {{rl_band_1}}, a little above its worst-case roof of {{rl_band_1_lo}} (it does not reload B for every nonzero) and the same as it achieves in cache.

**Interpretation.** H9 is **refuted** for sparse cases: the uniform and SpMV cases fall below even their worst-case bounds. The uniform case is not limited by bandwidth: it moves far less than the machine can stream. A core can only have a limited number of misses outstanding, so scattered two-line accesses are limited by latency and concurrency (**inferred**). The roofline with a streaming bandwidth is therefore a loose upper bound for random sparse access. The banded case is limited by the core at one thread, since its rate does not change with size. The k = 1 and SpMV cases lie below the ridge intensity, so their roof is the memory one, but they do not reach it. One-thread SpMV runs at {{rl_mv_1}} GFLOP/s, about its in-cache rate ({{spmv_incache}}), so the core limits it rather than memory (**inferred**).

# 7. Tiling, layout and structure

**Expectation (H5, H6, H7).** Tile width 32 is best and at least 1.5x faster than 4; unblocked i-k-j is at least 1.5x slower than blocked GEMM at n = 4096; column-major B and C are at least 3x slower; banded beats uniform by at least 1.5x; equal-row partitioning loses at least 1.5x on skewed rows.

![Figure 5. SpMM tile width (left), dense block sizes (middle), blocked against unblocked dense code (right).](../plots/tiling.png){width=100%}

{{table:tiling}}

**Result (measured).** Tile 32 is {{tile_2048_32v4}}x and {{tile_32768_32v4}}x faster than tile 4. At n = 2048, tile 64 is slightly faster still ({{tile_2048_64}} against {{tile_2048_32}}). Column-major B and C run at {{col_2048}} and {{col_32768}} GFLOP/s, {{col_2048_x}}x and {{col_32768_x}}x slower than the NEON row-major kernel and {{col_2048_sx}}x and {{col_32768_sx}}x slower than scalar row-major. For dense GEMM, sweeping kc from 32 to 2048 and mc from 12 to 2048 moves the rate only between {{kc_lo}} and {{kc_hi}} GFLOP/s, yet unblocked i-k-j at n = 4096 is {{ikj_simd_x}}x slower (NEON) and {{ikj_scalar_x}}x slower (scalar). The i-j-k order falls from {{ijk_256}} to {{ijk_1024}} GFLOP/s between n = 256 and 1024.

**Interpretation.** A wide tile makes one pass over the row's indices and values serve many columns. Column-major storage gives that up: it makes a full pass over the indices and values of A for every column of B. For dense GEMM the large gain comes from the register tile, which avoids a load and a store of C for every FMA, more than from cache block sizes: i-k-j is slow at every n (**inferred**). H5 is **partly supported** (64 beat 32 in one case). H6 is **partly supported**: the column-major kernel is more than 3x slower than the NEON kernel, but that ratio includes the loss of SIMD. Like for like, scalar against scalar, the layout costs about 2x, below the predicted 3x.

![Figure 6. Effect of sparsity structure and of the partitioning rule.](../plots/structure.png){width=68%}

{{table:structure}}

**Result and interpretation (measured).** Banded is {{st_band_x1}}x faster than uniform on one thread and {{st_band_x18}}x on 18. On skewed rows, equal rows per thread give {{st_skewed_rows}} GFLOP/s against {{st_skewed_dyn}} for nonzero-balanced dynamic chunks ({{st_skew_x}}x), because one thread receives the long rows. H7 is **supported**.

# 8. Conversion cost

**Expectation (H8).** At 1% density conversion pays for itself within one multiplication at k = 256, and needs more than 5 at k = 1.

![Figure 7. Conversion time and the number of multiplications that repays it.](../plots/conversion.png){width=85%}

{{table:conversion}}

**Result and interpretation (measured).** Conversion scans all mn entries, so even a very sparse matrix pays for the full scan; time then grows with the nonzeros written. At 1% it costs {{conv_ratio_k256}} sparse multiplications at k = 256 and {{conv_ratio_k1}} at k = 1. The saving per product shrinks as k falls or density approaches break-even, so the count needed rises: {{am_k256_1pct}} at 1% and {{am_k256_30pct}} at 30% for k = 256, and {{ai_mult}} at 1% for k = 1. Near break-even the count divides by a small difference and is not stable between runs. H8 is **supported**.

# 9. AI-resilience checkpoint and failure cases

**The plausible design.** A program holds a dense 2048 x 2048 matrix with 1% nonzeros and needs one matrix-vector product. The kernel benchmark says CSR takes {{ai_sparse_us}} microseconds against {{ai_dense_ms}} ms for dense, {{ai_kernel_x}}x faster, so the obvious "optimization" is to convert and use CSR.

**Why it is flawed (measured).** The benchmark starts from a matrix that is already in CSR. Converting costs {{ai_conv_ms}} ms, so the real path takes {{ai_total_ms}} ms, {{ai_loss_x}}x **slower** than dense. **Correction:** time conversion with the kernel and divide it over the number of products that will actually reuse the matrix; here CSR wins only from {{ai_mult}} products. The same rule applies to the break-even plot: it assumes the format is already built.

**A NEON kernel that does not help (H10).** NEON has no gather, so a vector SpMV must load the four x operands one lane at a time. It is at most {{gather_max}}x faster than the scalar kernel in cache and {{gather_big_lo}} to {{gather_big_hi}}x from n = 32768 up, where both fall from {{spmv_incache}} toward {{spmv_out}} GFLOP/s. H10 predicted at most 1.1x and is **partly supported**: the in-cache gain is slightly larger.

![Figure 8. SpMV with and without NEON (left); small problems on 1 and 18 threads (right, GFLOP/s).](../plots/failure.png){width=80%}

{{table:small}}

**Threads on small problems.** At n = 16 the dense product takes {{small_dense_16_t18}} microseconds on 18 threads, {{small_dense_16}}x longer than on one: the time is almost all waking and joining workers. Dense threading starts to pay off only between n = 128 and 256; the CSR case with k = 16 is still {{small_sparse_512}}x slower at n = 512 (**measured**).

**Errors found in this work.** (1) The first SpMM kernel processed leftover columns four at a time, so k = 16 ran entirely with narrow tiles; the break-even and small-size experiments were rerun after the fix. (2) The first benchmark passed a row-major B buffer to the column-major kernel, which silently multiplied a different matrix. The unit tests could not see this; the comparison of result sums across kernels did. The experiment was rerun. Both old data sets are kept in `data/raw/superseded/`.

# 10. Recommendations

- Use dense GEMM above roughly 20% to 30% density for large k on one thread, and above about {{be_2048_2048_2048_18}} on 18 threads at k = 2048. Use a vendor library (Accelerate) when allowed.
- Use CSR below that, with row-major B and C and a wide tile.
- Expect structure to matter: at equal nonzero count the generated banded matrix ran {{st_band_x18}}x faster than the generated uniform one on 18 threads. No reordering was tested, so how much of this a reordered matrix would gain, and at what cost, is unknown.
- Partition by nonzeros, not rows, and hand out several chunks per thread.
- Count conversion: for a handful of matrix-vector products, stay dense.
- Run small products on one thread.

# 11. Hypothesis scorecard

<div class="cap tcap">Table 13. Predictions from <code>docs/HYPOTHESES.md</code> against the results.</div>

| ID | Prediction (short) | Verdict | Evidence |
|---|---|---|---|
| H1 | SIMD: dense 3x to 4.5x, CSR 2x to 3.5x, SpMV at most 1.2x | Supported | {{dense_simd}}x; {{sp_small_simd}}x, {{sp_big_simd}}x; {{spmv_simd}}x |
| H2 | Dense threads 10x to 15x; static 20% slower; SIMD and threads multiply | Partly refuted | {{dense_thr}}x; matched blocks: dynamic over static {{mb_108_x}}x (108 rows), {{mb_18_x}}x (18 rows) |
| H2b | Matched blocks: tie at 1 per thread, dynamic 10% faster at 6; small blocks slower | Partly supported | {{mb_108_x}}x; {{mb_18_x}}x; static loses {{mb_small_cost_static}}x, dynamic {{mb_108_dynamic}} vs {{mb_18_dynamic}} |
| H3 | Break-even 15% to 35% (k = 2048), 20% to 50% (k = 1); stable with threads | Partly refuted | {{be_2048_2048_2048_1}}, {{be_2048_2048_1_1}}; 18 T: {{be_2048_2048_2048_18}}, {{be_2048_2048_1_18}} |
| H4 | Dense stays above 70%; random CSR loses 2x beyond L2 | Supported | {{d_min_frac}}; {{uni_drop}}x |
| H5 | Tile 32 best and 1.5x over 4; blocking 1.5x over i-k-j | Partly supported | {{tile_2048_32v4}}x, 64 best at n = 2048; {{ikj_simd_x}}x |
| H6 | Column-major at least 3x slower | Partly supported | scalar vs scalar {{col_2048_sx}}x, {{col_32768_sx}}x; vs NEON {{col_2048_x}}x, {{col_32768_x}}x |
| H7 | Banded 1.5x over uniform; equal rows 1.5x slower on skew | Supported | {{st_band_x1}}x; {{st_skew_x}}x |
| H8 | Conversion repaid in 1 product (k = 256), over 5 (k = 1) | Supported | {{am_k256_1pct}}; {{ai_mult}} |
| H9 | Dense above 60% of peak; sparse between roofline bounds | Dense supported, sparse refuted | {{d_peak_frac}}; uniform {{rl_uni_1}} vs bound {{rl_uni_1_lo}} |
| H10 | NEON gather SpMV at most 1.1x | Partly supported | up to {{gather_max}}x |

# 12. Limitations

- No core pinning exists, so placement is whatever the scheduler chose; 18-thread results mix two core types.
- No cache-miss or TLB counters; all cache explanations are inferred from timing, sizes and instruction counts.
- The host was not idle and had heavy swap use; one machine, one seed per matrix shape. Between two full runs, the 18-thread dense and best uniform CSR rates moved by 5% to 8% (first run in `data/raw/superseded/first_full_run/`).
- The hypotheses used knowledge from Projects 1, 2 and A1 on this machine, and their ordering before the code rests on file history in this session, not on a commit.
- The thread pool sleeps on a condition variable. A spinning pool would lower the small-size overhead and change the 18-thread break-even for small k.
- The dense kernel is a project baseline, not a tuned BLAS: block sizes are shared by all cases and small k is weak, which favors CSR there.
- Single precision only; CSC and SpGEMM were not implemented; no GPU work.

# 13. Reproducibility

Sources are in `src/`, tests in `tests/`, scripts in `scripts/`, raw samples in `data/raw/` ({{rows}} rows, {{configs}} configurations), processed tables in `data/processed/`, figures in `plots/`. From `Project-A2/`:

- `scripts/run_all.sh` builds, tests (with sanitizers), measures (about 11 minutes), analyzes, plots and writes the PDF and Word reports.
- `scripts/run_all.sh --no-measure` regenerates processed data, plots and the report from the saved raw data.

The README maps every table and figure to its data.

# Appendix A. AI-use note

- **Tool.** Claude Code (model Claude Sonnet 5.5), one session on 11 December 2026.
- **AI.** Dense and CSR kernels; correctness tests; SIMD and threading measurements; plots; break-even, working-set and roofline analysis; structure and conversion cost; failure cases, hypotheses and recommendations; report text.
- **Human.** Provided the assignment, a task brief with integrity rules and the test machine.
