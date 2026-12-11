<div class="title">Dense and Sparse Matrix Multiplication on an Apple M5 Max</div>
<div class="subtitle">ECSE 4320/6320 Advanced Computer Systems, Track A Project A2</div>
<div class="date">December 11, 2026</div>
<div class="date">Tiffany Cheng</div>

# Summary

A packed, blocked dense GEMM and a CSR times dense kernel were written in C with NEON and a thread pool, and compared on one machine in single precision. All results come from one run of the final code on 11 December 2026 (05:06 to 05:17).

- **Baselines (measured).** One thread of NEON dense GEMM reaches 131 GFLOP/s, 95% of the measured FMA peak, and is 4.12x faster than the scalar kernel. With 18 threads the combined speedup is 44.3x.
- **Break-even (measured).** For 2048 x 2048 and one thread, CSR is faster than dense below 30% density at k = 256, 21% at k = 2048 and 27% at k = 1. The value is close to the ratio of the two kernels' FLOP rates.
- **Memory behavior (measured).** With uniformly random columns the CSR kernel loses a factor of 8.77 as B grows from 64 KB to 128 MB; with banded columns it does not slow down at all.
- **Pitfall (measured).** At 1% density and k = 1 the CSR product is 23.6x faster than dense, but converting the matrix first makes a single product 9.70x slower than dense.
- **Failure cases (measured).** 18 threads are 198x slower than one on a 16 x 16 product, equal-row partitioning loses a factor of 4.07 on skewed rows, and a NEON SpMV gains almost nothing.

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
| Host state | Not idle: desktop applications and AI coding sessions stayed open, with about 21 GB of swap in use; 1-minute load between 1.8 and 7.9, the benchmark's own threads included |

**Method.** Timing uses `mach_absolute_time`; matrix generation and conversion of inputs are outside the timed region. Tables report medians and plot bands are interquartile ranges. Per-thread instructions, cycles and core type come from `thread_selfcounts`, a private Darwin interface used as in Project A1; no cache-miss counters are available. Thermal pressure was nonzero in 0 of 5,253 rows. Every benchmark process held a machine-wide lock so that it did not run at the same time as other measurement work on this laptop.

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

**Checks** (9,393 checks passed, `data/env/test_kernels.log`). Every kernel, tile width, schedule and thread count (1, 3, 18) is compared element by element with a double-precision triple loop, within the bound (n + 8) x eps x (|A||B|), on fixed and random shapes including 1 x 1, edge tiles, empty matrices and 100% density; the output buffer is filled with NaN first. Accelerate must pass the same comparison. CSR invariants are checked and dense-to-CSR conversion must reproduce the generator exactly. The checker is shown to reject one perturbed element. The same suite passes under AddressSanitizer with UBSan and under ThreadSanitizer. During the benchmarks, all kernels that multiplied the same operands (182 operand sets) agreed on the sum of the result.

# 3. SIMD and threading

**Expectation (H1, H2).** NEON gives 3x to 4.5x for dense, 2x to 3.5x for CSR with k = 256, at most 1.2x for SpMV. Dense scales 10x to 15x on 18 threads; equal static splitting is at least 20% slower than dynamic scheduling; SIMD and threads nearly multiply for dense and less so for memory-bound sparse cases. **H2b**, for matched block sizes: the two schedules are within 5% with one block per thread, dynamic is at least 10% faster with six, and 18-row blocks are slower than 108-row blocks under either.

![Figure 1. Speedup over one scalar thread. The cross is NEON (SpMV: scalar) with rows split equally among 18 threads.](../plots/speedup.png){width=100%}

<div class="cap tcap">Table 3. Baselines and speedups over one scalar thread. Threads alone and combined use 18 threads with dynamic scheduling. The last column is combined divided by (SIMD alone x threads alone). NEON for SpMV is the lane-load kernel.</div>

| Case | Scalar, 1 T (GFLOP/s) | NEON, 1 T (GFLOP/s) | SIMD alone | Threads alone | Combined | Of product |
|---|---|---|---|---|---|---|
| Dense, n = k = 2048 | 31.7 | 131 | 4.12x | 12.5x | 44.3x | 86% |
| CSR, n = 2048, k = 256, 5% | 19.1 | 46.2 | 2.43x | 10.9x | 22.3x | 84% |
| CSR, n = 16384, k = 256, 1% | 14.1 | 34.9 | 2.48x | 9.04x | 14.4x | 64% |
| CSR SpMV, n = 16384, 1% | 11.3 | 12.4 | 1.10x | 3.27x | 3.27x | 91% |

<div class="cap tcap">Table 4. Dense GEMM on 18 threads at matched block size (m = 1944, n = k = 2048, GFLOP/s). Spread is the interquartile range of the time over its median.</div>

| Rows per block | Blocks per thread | Static | Spread | Dynamic | Spread | Dynamic over static |
|---|---|---|---|---|---|---|
| 108 | 1 | 1,559 | 1% | 1,562 | 1% | 1.00x |
| 54 | 2 | 1,492 | 1% | 1,492 | 2% | 1.00x |
| 18 | 6 | 1,372 | 4% | 1,547 | 2% | 1.13x |

**Result (measured).** SIMD alone gives 4.12x for dense, 2.43x and 2.48x for the two CSR cases and 1.10x for SpMV. Threads alone give 12.5x for dense. Combined dense speedup is 44.3x, 86% of the product of the two; the larger CSR case reaches only 64% of the product. SpMV peaks at 8 threads (45.9 GFLOP/s) and falls to 37.0 at 18. Equal static splitting of the dense case gave 1,554 GFLOP/s against 1,406 for dynamic scheduling.

**Matched block size (measured).** The comparison above changes two things at once: static splitting uses one block of 114 rows per thread, dynamic scheduling uses blocks of 18. Table 4 varies them separately. With 108 or 54 rows per block, static and dynamic are equal (1.00x and 1.00x). With 18-row blocks dynamic is 1.13x faster (1,547 against 1,372 GFLOP/s). Going from 108 to 18 rows raises total cycles by 10% (static) and 11% (dynamic) for the same work.

**Interpretation.** H1 is **supported**. H2 is **partly refuted**: scaling and the SIMD-times-threads behavior match, but static splitting is nowhere 20% slower. It matches dynamic when blocks are large, and loses 1.13x only when both use small blocks. H2b is **supported** for the two schedule claims and **partly supported** for block size: small blocks cost cycles under both schedules, plausibly because each block reads the whole packed B again (**inferred**), but only the static schedule loses throughput. Dynamic keeps more cores busy (17.0 against 15.2 on average at 18 rows), which makes up the cost, consistent with balancing cores of unequal speed: 18 cores reach 1,910 GFLOP/s of FMA although the 6 Super cores alone reach 807 (**inferred**). The matched runs use m = 1944 so that blocks divide evenly. They do not explain why default dynamic scheduling at m = 2048 reaches only 1,406 GFLOP/s, below the 1,547 it reaches at m = 1944 with the same block size; The saved counters split that gap (**measured**): per row of A, the m = 2048 run used 5% more cycles, it kept 4% fewer cores busy, and its clock was 1% lower. Why is **not known**; uneven division of the 114 blocks is one untested possibility (**hypothesis**). SpMV at this size lasts about 0.1 to 0.5 ms, close to the cost of waking the pool (Section 9), which is the likely reason it gets worse beyond 8 threads (**inferred**).

# 4. Density break-even

**Expectation (H3).** At m = n = k = 2048 and one thread, break-even lies between 15% and 35%; for k = 1 between 20% and 50%; 18 threads move it by less than 1.5x.

![Figure 2. Time per multiply against density, 2048 x 2048 A. Dashed line: interpolated break-even.](../plots/breakeven.png){width=100%}

<div class="cap tcap">Table 5. Break-even density (CSR faster below it). Rates are for one thread; the sparse rate counts useful FLOPs at 20% density. Their ratio approximates the one-thread break-even.</div>

| A (m x n) | k | Dense GFLOP/s | CSR GFLOP/s | Ratio | Break-even, 1 T | Break-even, 18 T | Dense ms, 1 T | Dense ms, 18 T |
|---|---|---|---|---|---|---|---|---|
| 2048 x 2048 | 1 | 42.7 | 11.7 | 27% | 27% | 1.8% | 0.197 | 0.0962 |
| 2048 x 2048 | 16 | 80.1 | 38.9 | 49% | 47% | above 50% | 1.68 | 0.254 |
| 2048 x 2048 | 64 | 115 | 39.5 | 34% | 31% | 36% | 4.68 | 0.474 |
| 2048 x 2048 | 256 | 128 | 40.2 | 31% | 30% | 27% | 16.8 | 1.36 |
| 2048 x 2048 | 2048 | 130 | 26.8 | 21% | 21% | 12% | 132 | 12.2 |
| 8192 x 2048 | 256 | 128 | 40.1 | 31% | 30% | 28% | 67.0 | 5.38 |
| 2048 x 8192 | 256 | 125 | 31.2 | 25% | 25% | 17% | 68.7 | 5.32 |
| 8192 x 8192 | 64 | 110 | 37.3 | 34% | 30% | 32% | 77.7 | 6.25 |

**Result (measured).** Dense time does not depend on the density of A (spread 0.5% over 0.1% to 100%), while one-thread CSR time rises roughly in proportion to the nonzeros. One-thread break-even is 21% at k = 2048 and 27% at k = 1. The rectangular cases give 30% (8192 x 2048) and 25% (2048 x 8192) at k = 256. With 18 threads it moves to 12% at k = 2048 and 1.8% at k = 1.

**Interpretation.** CSR does d times the arithmetic of dense but at a lower rate per useful FLOP: it reloads a value and a column index for each nonzero and cannot use the 6 x 16 register tile. Setting d / sparse rate = 1 / dense rate gives a break-even near the rate ratio in Table 5 (**inferred** model; at one thread it is within 4.1 points in all eight cases). The 47% at k = 16 reflects this dense kernel more than the format: it reaches only 80.1 GFLOP/s there, probably because each packed element of A is used just 16 times (**inferred**). H3 is **supported** for one thread and **refuted** for 18. At k = 2048 CSR gained less from threads than dense did (**inferred** from the lower break-even). At k = 1 and 16 both kernels take about 0.1 to 0.3 ms, largely thread wake-up, so those 18-thread values say little about the formats; the k = 1 value changed severalfold between two runs of the same kernels.

# 5. Working-set transitions

**Expectation (H4).** Blocked dense GEMM keeps at least 70% of its best rate from n = 128 to 4096. CSR with random columns loses at least 2x once B exceeds the L2 cache.

![Figure 3. Throughput against problem size.](../plots/wset.png){width=100%}

<div class="cap tcap">Table 6. CSR x dense with 32 nonzeros per row and k = 64. Cycles and instructions per nonzero are for one thread, from the per-thread counters.</div>

| n | Size of B | Uniform GFLOP/s | cyc/nnz | instr/nnz | Banded GFLOP/s | cyc/nnz | instr/nnz | Uniform, 18 T | Banded, 18 T |
|---|---|---|---|---|---|---|---|---|---|
| 256 | 64 KB | 70.2 | 7.79 | 38.9 | 70.5 | 7.78 | 38.9 | 11.9 | 11.7 |
| 2048 | 512 KB | 51.4 | 10.8 | 38.7 | 70.9 | 7.77 | 38.7 | 78.0 | 79.6 |
| 16384 | 4 MB | 39.9 | 13.9 | 38.7 | 69.7 | 7.92 | 38.7 | 307 | 432 |
| 65536 | 16 MB | 29.6 | 18.7 | 38.7 | 69.5 | 7.94 | 38.7 | 201 | 654 |
| 131072 | 32 MB | 18.6 | 30.6 | 38.7 | 69.9 | 7.92 | 38.7 | 144 | 705 |
| 262144 | 64 MB | 10.7 | 54.5 | 38.7 | 70.0 | 7.93 | 38.7 | 106 | 774 |
| 524288 | 128 MB | 8.01 | 73.2 | 38.7 | 69.8 | 7.93 | 38.7 | 79.4 | 822 |

**Result (measured).** One-thread dense GEMM rises from 48.6 GFLOP/s at n = 32 to 132, and stays at or above 85% of the best from n = 128 up. CSR with uniform columns falls from 70.2 to 8.01 GFLOP/s; the banded matrix stays between 69.3 and 71.8. Cycles per nonzero go from 7.79 to 73.2 for uniform columns at an unchanged instruction count. On 18 threads the uniform case peaks at 307 GFLOP/s (B = 4 MB) and drops to 79.4, while banded reaches 822.

**Interpretation.** H4 is **supported**. Dense GEMM does many FLOPs per byte, so packing keeps it compute-bound at every size. For CSR the matrix itself is streamed in order in both cases; what differs is the order of accesses to B. Banded rows reuse nearby rows of B that are still cached, whereas uniform rows touch two random 128 B lines per nonzero, and the added cycles are waits for those lines (**inferred**; no miss counters). The uniform curve starts falling already past L1D, as expected for random access. At small sizes 18 threads are slower than one because each call wakes the pool.

Accelerate runs at 1,666 to 1,915 GFLOP/s on one thread from n = 192 up, 14.7x this kernel and above the NEON peak of a core. It probably uses the matrix unit (SME) of the chip (**inferred**), which this project does not.

# 6. Roofline

**Expectation (H9).** Large dense GEMM reaches at least 60% of the one-core NEON peak. Large sparse cases land between the bounds given by best-case and worst-case arithmetic intensity times DRAM bandwidth.

<div class="cap tcap">Table 7. Measured ceilings: FMA throughput (GFLOP/s) and 256 MB memory bandwidth (GB/s). The ridge is peak divided by the higher bandwidth. Last column: share of cycles on Super cores.</div>

| Threads | NEON peak | Scalar peak | Read | Triad | Ridge (FLOP/B) | Super share |
|---|---|---|---|---|---|---|
| 1 | 138 | 34.6 | 89.4 | 127 | 1.1 | 100% |
| 6 | 807 | 203 | 170 | 309 | 2.6 | 100% |
| 18 | 1,910 | 476 | 232 | 304 | 6.3 | 34% |

Arithmetic intensity counts compulsory traffic: dense, 2mnk FLOP over 4(mn + nk + mk) bytes; CSR, 2 nnz k FLOP over 8 nnz (value and index) + 8(m + 1) (row pointers) + 4mk (C) + B, where B is counted once (best) or as 4k bytes for every nonzero (worst). The memory roof is the higher of the read and triad rates: a single read stream was slower than three triad streams.

![Figure 4. Roofline for one and 18 threads.](../plots/roofline.png){width=100%}

<div class="cap tcap">Table 8. Roofline placement. Intensity (FLOP/byte) is a range for sparse cases: worst case reloads a row of B for every nonzero, best case loads B once. Roof = min(NEON peak, intensity x bandwidth), in GFLOP/s.</div>

| Case | Intensity | Roof, 1 T | Measured, 1 T | Roof, 18 T | Measured, 18 T |
|---|---|---|---|---|---|
| Dense GEMM, n = 2048 | 341 | 138 | 130 | 1,910 | 1,412 |
| Dense, k = 1 | 0.5 | 63.4 | 42.7 | 152 | 87.2 |
| CSR, n = 524288, uniform, k = 64 | 0.47 to 5.28 | 59.7 to 138 | 8.01 | 143 to 1,606 | 79.4 |
| CSR, n = 524288, banded, k = 64 | 0.47 to 5.28 | 59.7 to 138 | 69.8 | 143 to 1,606 | 822 |
| CSR SpMV, n = 16384, 1% | 0.166 to 0.247 | 21.0 to 31.3 | 11.3 | 50.4 to 75.2 | 37.1 |

**Result (measured).** Dense GEMM sits just under the compute roof (130 of 138 GFLOP/s on one thread). The large uniform CSR case reaches 8.01 GFLOP/s, far below even its worst-case roof of 59.7; at worst-case intensity this is only 17.0 GB/s of traffic. The banded case reaches 69.8, a little above its worst-case roof of 59.7 (it does not reload B for every nonzero) and the same as it achieves in cache.

**Interpretation.** H9 is **refuted** for sparse cases: the uniform and SpMV cases fall below even their worst-case bounds. The uniform case is not limited by bandwidth: it moves far less than the machine can stream. A core can only have a limited number of misses outstanding, so scattered two-line accesses are limited by latency and concurrency (**inferred**). The roofline with a streaming bandwidth is therefore a loose upper bound for random sparse access. The banded case is limited by the core at one thread, since its rate does not change with size. The k = 1 and SpMV cases lie below the ridge intensity, so their roof is the memory one, but they do not reach it. One-thread SpMV runs at 11.3 GFLOP/s, about its in-cache rate (11.4), so the core limits it rather than memory (**inferred**).

# 7. Tiling, layout and structure

**Expectation (H5, H6, H7).** Tile width 32 is best and at least 1.5x faster than 4; unblocked i-k-j is at least 1.5x slower than blocked GEMM at n = 4096; column-major B and C are at least 3x slower; banded beats uniform by at least 1.5x; equal-row partitioning loses at least 1.5x on skewed rows.

![Figure 5. SpMM tile width (left), dense block sizes (middle), blocked against unblocked dense code (right).](../plots/tiling.png){width=100%}

<div class="cap tcap">Table 9. CSR x dense, k = 256, one thread (GFLOP/s). The column-major kernel does one scalar matrix-vector product per column.</div>

| Case | Tile 4 | Tile 8 | Tile 16 | Tile 32 | Tile 64 | Scalar, row-major | Column-major B, C |
|---|---|---|---|---|---|---|---|
| n = 2048, 2% | 18.9 | 30.7 | 38.3 | 47.6 | 50.7 | 23.0 | 11.1 |
| n = 32768, 0.2% | 10.6 | 16.1 | 23.5 | 27.6 | 27.1 | 15.4 | 7.45 |

**Result (measured).** Tile 32 is 2.51x and 2.60x faster than tile 4. At n = 2048, tile 64 is slightly faster still (50.7 against 47.6). Column-major B and C run at 11.1 and 7.45 GFLOP/s, 4.31x and 3.70x slower than the NEON row-major kernel and 2.08x and 2.07x slower than scalar row-major. For dense GEMM, sweeping kc from 32 to 2048 and mc from 12 to 2048 moves the rate only between 124 and 131 GFLOP/s, yet unblocked i-k-j at n = 4096 is 3.65x slower (NEON) and 3.67x slower (scalar). The i-j-k order falls from 3.57 to 2.05 GFLOP/s between n = 256 and 1024.

**Interpretation.** A wide tile makes one pass over the row's indices and values serve many columns. Column-major storage gives that up: it makes a full pass over the indices and values of A for every column of B. For dense GEMM the large gain comes from the register tile, which avoids a load and a store of C for every FMA, more than from cache block sizes: i-k-j is slow at every n (**inferred**). H5 is **partly supported** (64 beat 32 in one case). H6 is **partly supported**: the column-major kernel is more than 3x slower than the NEON kernel, but that ratio includes the loss of SIMD. Like for like, scalar against scalar, the layout costs about 2x, below the predicted 3x.

![Figure 6. Effect of sparsity structure and of the partitioning rule.](../plots/structure.png){width=68%}

<div class="cap tcap">Table 10. Same nonzero count (about 4.2 million; n = 65536, k = 64), different placement (GFLOP/s).</div>

| Structure | 1 thread | 18 T, equal rows | 18 T, equal nnz | 18 T, dynamic by nnz | Dynamic over 1 T |
|---|---|---|---|---|---|
| Uniform | 31.2 | 200 | 203 | 221 | 7.10x |
| Banded | 69.9 | 733 | 764 | 740 | 10.6x |
| 8 x 8 blocks | 58.8 | 520 | 527 | 563 | 9.59x |
| Skewed row lengths | 29.4 | 52.9 | 189 | 216 | 7.33x |

**Result and interpretation (measured).** Banded is 2.24x faster than uniform on one thread and 3.34x on 18. On skewed rows, equal rows per thread give 52.9 GFLOP/s against 216 for nonzero-balanced dynamic chunks (4.07x), because one thread receives the long rows. H7 is **supported**.

# 8. Conversion cost

**Expectation (H8).** At 1% density conversion pays for itself within one multiplication at k = 256, and needs more than 5 at k = 1.

![Figure 7. Conversion time and the number of multiplications that repays it.](../plots/conversion.png){width=85%}

<div class="cap tcap">Table 11. Dense to CSR conversion, n = 2048: time and the number of multiplications after which convert-then-CSR is cheaper than dense ("never": CSR is not faster at that density).</div>

| Density | Convert ms, 1 T | Convert ms, 18 T | k=1 | k=16 | k=64 | k=256 | k=2048 | k=256, 18 T |
|---|---|---|---|---|---|---|---|---|
| 0.1% | 1.58 | 0.26 | 9 | 1 | 1 | 1 | 1 | 1 |
| 1% | 1.90 | 0.25 | 11 | 2 | 1 | 1 | 1 | 1 |
| 5% | 2.87 | 0.316 | 19 | 2 | 1 | 1 | 1 | 1 |
| 10% | 4.07 | 0.389 | 34 | 4 | 2 | 1 | 1 | 1 |
| 20% | 6.50 | 0.531 | 124 | 7 | 4 | 2 | 2 | 2 |
| 30% | 9.53 | 0.689 | never | 16 | 63 | 113 | never | never |

**Result and interpretation (measured).** Conversion scans all mn entries, so even a very sparse matrix pays for the full scan; time then grows with the nonzeros written. At 1% it costs 4.36 sparse multiplications at k = 256 and 228 at k = 1. The saving per product shrinks as k falls or density approaches break-even, so the count needed rises: 1 at 1% and 113 at 30% for k = 256, and 11 at 1% for k = 1. Near break-even the count divides by a small difference and is not stable between runs. H8 is **supported**.

# 9. AI-resilience checkpoint and failure cases

**The plausible design.** A program holds a dense 2048 x 2048 matrix with 1% nonzeros and needs one matrix-vector product. The kernel benchmark says CSR takes 8.34 microseconds against 0.197 ms for dense, 23.6x faster, so the obvious "optimization" is to convert and use CSR.

**Why it is flawed (measured).** The benchmark starts from a matrix that is already in CSR. Converting costs 1.90 ms, so the real path takes 1.91 ms, 9.70x **slower** than dense. **Correction:** time conversion with the kernel and divide it over the number of products that will actually reuse the matrix; here CSR wins only from 11 products. The same rule applies to the break-even plot: it assumes the format is already built.

**A NEON kernel that does not help (H10).** NEON has no gather, so a vector SpMV must load the four x operands one lane at a time. It is at most 1.14x faster than the scalar kernel in cache and 0.98 to 1.05x from n = 32768 up, where both fall from 11.4 toward 3.60 GFLOP/s. H10 predicted at most 1.1x and is **partly supported**: the in-cache gain is slightly larger.

![Figure 8. SpMV with and without NEON (left); small problems on 1 and 18 threads (right, GFLOP/s).](../plots/failure.png){width=80%}

<div class="cap tcap">Table 12. Time per multiply in microseconds for small problems (dense: n = m = k; CSR: 5%, k = 16).</div>

| n | Dense, 1 T | Dense, 18 T | CSR, 1 T | CSR, 18 T |
|---|---|---|---|---|
| 16 | 0.686 | 136 | 0.293 | 52.4 |
| 64 | 5.53 | 108 | 0.419 | 71.5 |
| 128 | 37.5 | 123 | 0.79 | 58.9 |
| 256 | 267 | 169 | 2.16 | 88.3 |
| 512 | 2,070 | 300 | 7.93 | 73.3 |

**Threads on small problems.** At n = 16 the dense product takes 136 microseconds on 18 threads, 198x longer than on one: the time is almost all waking and joining workers. Dense threading starts to pay off only between n = 128 and 256; the CSR case with k = 16 is still 9.25x slower at n = 512 (**measured**).

**Errors found in this work.** (1) The first SpMM kernel processed leftover columns four at a time, so k = 16 ran entirely with narrow tiles; the break-even and small-size experiments were rerun after the fix. (2) The first benchmark passed a row-major B buffer to the column-major kernel, which silently multiplied a different matrix. The unit tests could not see this; the comparison of result sums across kernels did. The experiment was rerun. Both old data sets are kept in `data/raw/superseded/`.

# 10. Recommendations

- Use dense GEMM above roughly 20% to 30% density for large k on one thread, and above about 12% on 18 threads at k = 2048. Use a vendor library (Accelerate) when allowed.
- Use CSR below that, with row-major B and C and a wide tile.
- Expect structure to matter: at equal nonzero count the generated banded matrix ran 3.34x faster than the generated uniform one on 18 threads. No reordering was tested, so how much of this a reordered matrix would gain, and at what cost, is unknown.
- Partition by nonzeros, not rows, and hand out several chunks per thread.
- Count conversion: for a handful of matrix-vector products, stay dense.
- Run small products on one thread.

# 11. Hypothesis scorecard

<div class="cap tcap">Table 13. Predictions from <code>docs/HYPOTHESES.md</code> against the results.</div>

| ID | Prediction (short) | Verdict | Evidence |
|---|---|---|---|
| H1 | SIMD: dense 3x to 4.5x, CSR 2x to 3.5x, SpMV at most 1.2x | Supported | 4.12x; 2.43x, 2.48x; 1.10x |
| H2 | Dense threads 10x to 15x; static 20% slower; SIMD and threads multiply | Partly refuted | 12.5x; matched blocks: dynamic over static 1.00x (108 rows), 1.13x (18 rows) |
| H2b | Matched blocks: tie at 1 per thread, dynamic 10% faster at 6; small blocks slower | Partly supported | 1.00x; 1.13x; static loses 1.14x, dynamic 1,562 vs 1,547 |
| H3 | Break-even 15% to 35% (k = 2048), 20% to 50% (k = 1); stable with threads | Partly refuted | 21%, 27%; 18 T: 12%, 1.8% |
| H4 | Dense stays above 70%; random CSR loses 2x beyond L2 | Supported | 85%; 8.77x |
| H5 | Tile 32 best and 1.5x over 4; blocking 1.5x over i-k-j | Partly supported | 2.51x, 64 best at n = 2048; 3.65x |
| H6 | Column-major at least 3x slower | Partly supported | scalar vs scalar 2.08x, 2.07x; vs NEON 4.31x, 3.70x |
| H7 | Banded 1.5x over uniform; equal rows 1.5x slower on skew | Supported | 2.24x; 4.07x |
| H8 | Conversion repaid in 1 product (k = 256), over 5 (k = 1) | Supported | 1; 11 |
| H9 | Dense above 60% of peak; sparse between roofline bounds | Dense supported, sparse refuted | 95%; uniform 8.01 vs bound 59.7 |
| H10 | NEON gather SpMV at most 1.1x | Partly supported | up to 1.14x |

# 12. Limitations

- No core pinning exists, so placement is whatever the scheduler chose; 18-thread results mix two core types.
- No cache-miss or TLB counters; all cache explanations are inferred from timing, sizes and instruction counts.
- The host was not idle and had heavy swap use; one machine, one seed per matrix shape. Between two full runs, the 18-thread dense and best uniform CSR rates moved by 5% to 8% (first run in `data/raw/superseded/first_full_run/`).
- The hypotheses used knowledge from Projects 1, 2 and A1 on this machine, and their ordering before the code rests on file history in this session, not on a commit.
- The thread pool sleeps on a condition variable. A spinning pool would lower the small-size overhead and change the 18-thread break-even for small k.
- The dense kernel is a project baseline, not a tuned BLAS: block sizes are shared by all cases and small k is weak, which favors CSR there.
- Single precision only; CSC and SpGEMM were not implemented; no GPU work.

# 13. Reproducibility

Sources are in `src/`, tests in `tests/`, scripts in `scripts/`, raw samples in `data/raw/` (5,253 rows, 582 configurations), processed tables in `data/processed/`, figures in `plots/`. From `Project-A2/`:

- `scripts/run_all.sh` builds, tests (with sanitizers), measures (about 11 minutes), analyzes, plots and writes the PDF and Word reports.
- `scripts/run_all.sh --no-measure` regenerates processed data, plots and the report from the saved raw data.

The README maps every table and figure to its data.

# Appendix A. AI-use note

- **Tool.** Claude Code (model Claude Sonnet 5.5), one session on 11 December 2026.
- **AI.** Dense and CSR kernels; correctness tests; SIMD and threading measurements; plots; break-even, working-set and roofline analysis; structure and conversion cost; failure cases, hypotheses and recommendations; report text.
- **Human.** Provided the assignment, a task brief with integrity rules and the test machine.
