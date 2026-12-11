# Project A2 hypotheses

Written on 2026-12-11 before any Project A2 code was built or run. They are informed, not blind: they lean on measurements from Projects 1, 2 and A1 on the same machine (single-core NEON f32 FMA peak about 146 GFLOP/s, single-core DRAM read about 95 GB/s, L1D 128 KB and L2 16 MB on Super cores, 8 MB L2 on Performance cores).

Notation: C = A B with A of size m x n (dense or CSR), B of size n x k and C of size m x k, single precision. Density d = nnz / (m n). Sparse GFLOP/s counts useful work only, 2 nnz k.

- **H1 SIMD, one thread.** Dense GEMM: NEON is 3x to 4.5x faster than scalar code with the same blocking. CSR SpMM with k = 256: NEON is 2x to 3.5x faster than scalar. CSR with k = 1 (SpMV): SIMD gives at most 1.2x.
- **H2 Threads.** On 18 threads, dense GEMM with dynamic scheduling is 10x to 15x faster than on 1, and equal static splitting is at least 20% slower than dynamic because the two core types differ in speed. SIMD and threading combine to within 20% of the product of their separate speedups for dense, and less for memory-bound sparse cases.
- **H3 Break-even density.** For m = n = k = 2048, one thread, NEON for both, sparse and dense take equal time at a density between 15% and 35%. For k = 1 the break-even is between 20% and 50%. On 18 threads it stays within 1.5x of the one-thread value.
- **H4 Working set.** Blocked dense GEMM stays above 70% of its best rate from n = 128 to 4096. CSR SpMM throughput per nonzero falls by at least 2x once B no longer fits in the last private-tier cache (L2) when column indices are uniformly random.
- **H5 Tiling.** The best NEON SpMM tile width is 32 columns and is at least 1.5x faster than width 4. Unblocked i-k-j dense code is at least 1.5x slower than the blocked kernel at n = 4096.
- **H6 Layout.** With column-major B and C, CSR SpMM (one SpMV per column) is at least 3x slower than with row-major B and C for k = 256.
- **H7 Structure.** At equal nnz, a banded matrix is at least 1.5x faster than a uniformly random one once B exceeds L2. For a matrix with strongly skewed row lengths on 18 threads, splitting rows equally is at least 1.5x slower than splitting by nonzeros with dynamic scheduling.
- **H8 Conversion.** Dense-to-CSR conversion pays for itself within one multiplication at d = 1% and k = 256, and needs more than 5 multiplications at k = 1.
- **H9 Roofline.** Large dense GEMM reaches at least 60% of the measured one-core NEON peak. Large sparse cases fall between the performance bounds given by their best-case and worst-case arithmetic intensity times measured DRAM bandwidth, and are memory-bound.
- **H10 (AI-resilience).** A NEON SpMV that processes 4 nonzeros per instruction, loading the 4 operands of x one lane at a time, is no more than 1.1x faster than scalar code.

Expected failure modes: sparse formats lose at high density; threading loses at small sizes because of wake-up cost; and results on a laptop with other applications open may be noisy.

## Added 2026-12-11 05:05, after the first full run and before the matched-block run

The first run compared static splitting (one block of 114 rows per thread) with dynamic scheduling (blocks of 18 rows), so schedule and block size changed together. This follow-up was prompted by a second AI review.

- **H2b Matched block size.** m = 1944, n = k = 2048, 18 threads, so that blocks of 108, 54 and 18 rows give exactly 1, 2 and 6 blocks per thread. Static means round-robin assignment of blocks, dynamic means a shared counter. (a) With one block per thread the two schedules are within 5% of each other, because there is nothing to balance. (b) With 6 blocks per thread dynamic is at least 10% faster than static, because the core types differ in speed. (c) Under either schedule, 18-row blocks are slower than 108-row blocks.
