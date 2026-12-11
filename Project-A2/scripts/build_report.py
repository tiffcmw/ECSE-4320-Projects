#!/usr/bin/env python3
"""report_src/REPORT.template.md + data/processed -> report_src/REPORT.md.

Every measured number in the report comes from here: {{name}} is a value computed from
data/processed, {{table:name}} a generated table. The build fails on an unknown name, on an
unused table, or on an en or em dash. (Same scheme as Project A1.)"""
import csv
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROC = os.path.join(ROOT, "data", "processed")
THREADS = [1, 2, 4, 6, 8, 12, 18]
V, T = {}, {}


def read(name):
    return list(csv.DictReader(open(os.path.join(PROC, name + ".csv"))))


S, BE, AM, INFO = read("summary"), read("breakeven"), read("amortization"), read("run_info")[0]


def one(exp, **kw):
    def ok(r):
        for k, v in kw.items():
            if isinstance(v, str):
                if r[k] != v:
                    return False
            elif abs(float(r[k]) - v) > 1e-9 * max(1, abs(v)) + 1e-7:
                return False
        return True
    rows = [r for r in S if r["exp"] == exp and ok(r)]
    if len(rows) != 1:
        raise SystemExit(f"{exp} {kw}: {len(rows)} matches")
    return rows[0]


def f(x):
    """three significant figures without exponent notation"""
    x = float(x)
    if x >= 100:
        return f"{x:,.0f}"
    if x >= 10:
        return f"{x:.1f}"
    if x >= 1:
        return f"{x:.2f}"
    return f"{x:.3g}"


def gf(exp, **kw):
    return float(one(exp, **kw)["gflops"])


def ns(exp, **kw):
    return float(one(exp, **kw)["ns"])


def table(name, caption, header, rows):
    md = [f'<div class="cap tcap">{caption}</div>', "", "| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    md += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    T[name] = "\n".join(md)


def peaks():
    rows = []
    for t in (1, 6, 18):
        vals = [gf("peaks", op="fma", threads=t, impl="simd"), gf("peaks", op="fma", threads=t, impl="scalar"),
                float(one("peaks", op="read", threads=t, size=1 << 28)["gbps"]),
                float(one("peaks", op="triad", threads=t, size=1 << 28)["gbps"])]
        share = float(one("peaks", op="fma", threads=t, impl="simd")["super_share"])
        for name, v in zip(("peak", "speak", "read", "triad"), vals):
            V[f"{name}{t}"] = f(v)
        V[f"bw{t}"] = f(max(vals[2:]))
        rows.append([t, *map(f, vals), f"{vals[0] / max(vals[2:]):.1f}", f"{share:.0%}"])
    table("peaks", "Table 7. Measured ceilings: FMA throughput (GFLOP/s) and 256 MB memory bandwidth (GB/s). The ridge is "
          "peak divided by the higher bandwidth. Last column: share of cycles on Super cores.",
          ["Threads", "NEON peak", "Scalar peak", "Read", "Triad", "Ridge (FLOP/B)", "Super share"], rows)


SPEED = [("dense", "dense", 2048, 2048, 1.0, "Dense, n = k = 2048"),
         ("sp_small", "sparse", 2048, 256, 0.05, "CSR, n = 2048, k = 256, 5%"),
         ("sp_big", "sparse", 16384, 256, 0.01, "CSR, n = 16384, k = 256, 1%"),
         ("spmv", "sparse", 16384, 1, 0.01, "CSR SpMV, n = 16384, 1%")]


def speedup():
    rows = []
    for key, op, n, k, d, label in SPEED:
        vec = "gather" if k == 1 else "simd"
        q = dict(op=op, n=n, k=k, density=d)
        base = ns("speedup", threads=1, impl="scalar", **q)
        simd = base / ns("speedup", threads=1, impl=vec, **q)
        thr = base / ns("speedup", threads=18, impl="scalar", sched="dynamic", **q)
        both = base / ns("speedup", threads=18, impl=vec, sched="dynamic", **q)
        stat = gf("speedup", threads=18, sched="rows", **q)
        dyn = gf("speedup", threads=18, impl="scalar" if k == 1 else "simd", sched="dynamic", **q)
        V[f"{key}_simd"], V[f"{key}_thr"], V[f"{key}_both"] = f(simd), f(thr), f(both)
        V[f"{key}_frac"] = f"{both / (simd * thr):.0%}"
        V[f"{key}_scalar_gf"] = f(gf("speedup", threads=1, impl="scalar", **q))
        V[f"{key}_simd_gf"] = f(gf("speedup", threads=1, impl=vec, **q))
        V[f"{key}_static_gf"], V[f"{key}_dyn_gf"] = f(stat), f(dyn)
        curve = [gf("speedup", threads=t, impl=vec, sched="dynamic", **q) for t in THREADS]
        V[f"{key}_best_t"] = str(THREADS[curve.index(max(curve))])
        V[f"{key}_best_gf"], V[f"{key}_18_gf"] = f(max(curve)), f(curve[-1])
        rows.append([label, V[f"{key}_scalar_gf"], V[f"{key}_simd_gf"], f"{f(simd)}x", f"{f(thr)}x", f"{f(both)}x",
                     V[f"{key}_frac"]])
    table("speedup", "Table 3. Baselines and speedups over one scalar thread. Threads alone and combined use 18 threads with "
          "dynamic scheduling. The last column is combined divided by (SIMD alone x threads alone). NEON for SpMV is the "
          "lane-load kernel.",
          ["Case", "Scalar, 1 T (GFLOP/s)", "NEON, 1 T (GFLOP/s)", "SIMD alone", "Threads alone", "Combined",
           "Of product"], rows)


def sched():
    rows, r = [], {}
    for block in (108, 54, 18):
        for s in ("rows", "dynamic"):
            r[block, s] = gf("sched", sched=s, block=block)
            c = one("sched", sched=s, block=block)
            V[f"mb_{block}_{s}"] = f(r[block, s])
            V[f"mb_{block}_{s}_iqr"] = f"{100 * (float(c['ns_q3']) - float(c['ns_q1'])) / float(c['ns']):.0f}%"
        V[f"mb_{block}_x"] = f"{r[block, 'dynamic'] / r[block, 'rows']:.2f}"
        rows.append([block, 1944 // block // 18, f(r[block, "rows"]), V[f"mb_{block}_rows_iqr"], f(r[block, "dynamic"]),
                     V[f"mb_{block}_dynamic_iqr"], V[f"mb_{block}_x"] + "x"])
    V["mb_small_cost_static"] = f"{r[108, 'rows'] / r[18, 'rows']:.2f}"
    for s in ("rows", "dynamic"):
        small, big = one("sched", sched=s, block=18), one("sched", sched=s, block=108)
        V[f"mb_cyc_{s}"] = f"{100 * (float(small['cycles']) / float(big['cycles']) - 1):.0f}%"
        V[f"mb_busy_{s}"] = f"{float(small['busy_cores']):.1f}"
    table("sched", "Table 4. Dense GEMM on 18 threads at matched block size (m = 1944, n = k = 2048, GFLOP/s). Spread is "
          "the interquartile range of the time over its median.",
          ["Rows per block", "Blocks per thread", "Static", "Spread", "Dynamic", "Spread", "Dynamic over static"], rows)


def pct(x):
    return f"{100 * float(x):.2g}%"


def breakeven():
    def get(m, n, k, t):
        return [r for r in BE if (int(r["m"]), int(r["n"]), int(r["k"]), int(r["threads"])) == (m, n, k, t)][0]

    def show(r):
        if r["kind"] == "above":
            return f"above {pct(r['breakeven'])}"
        return pct(r["breakeven"])

    rows = []
    shapes = [(2048, 2048, 1), (2048, 2048, 16), (2048, 2048, 64), (2048, 2048, 256), (2048, 2048, 2048),
              (8192, 2048, 256), (2048, 8192, 256), (8192, 8192, 64)]
    for m, n, k in shapes:
        a, b = get(m, n, k, 1), get(m, n, k, 18)
        key = f"be_{m}_{n}_{k}"
        V[f"{key}_1"], V[f"{key}_18"] = show(a), show(b)
        dense_gf = gf("breakeven", op="dense", m=m, n=n, k=k, threads=1, density=1.0)
        sp = gf("breakeven", op="sparse", m=m, n=n, k=k, threads=1, density=0.2)
        V[f"{key}_dense_gf"], V[f"{key}_sparse_gf"] = f(dense_gf), f(sp)
        V[f"{key}_ratio"] = str(sp / dense_gf)
        rows.append([f"{m} x {n}", k, f(dense_gf), f(sp), f"{sp / dense_gf:.0%}", show(a), show(b), f(a["dense_ms"]), f(b["dense_ms"])])
    errs = [abs(100 * (float(get(m, n, k, 1)["breakeven"]) - float(V[f"be_{m}_{n}_{k}_ratio"]))) for m, n, k in shapes]
    V["be_model_pts"] = f"{max(errs):.1f}"
    table("breakeven", "Table 5. Break-even density (CSR faster below it). Rates are for one thread; the sparse rate counts "
          "useful FLOPs at 20% density. Their ratio approximates the one-thread break-even.",
          ["A (m x n)", "k", "Dense GFLOP/s", "CSR GFLOP/s", "Ratio", "Break-even, 1 T", "Break-even, 18 T",
           "Dense ms, 1 T", "Dense ms, 18 T"], rows)
    ctl = [ns("breakeven", op="dense", m=2048, n=2048, k=256, threads=1, density=d) for d in (0.001, 0.1, 0.5, 1.0)]
    V["dense_ctl"] = f"{100 * (max(ctl) / min(ctl) - 1):.1f}"


def wset():
    d = {n: gf("wset", op="dense", n=n, threads=1, impl="simd") for n in
         (32, 64, 96, 128, 192, 256, 384, 512, 768, 1024, 1536, 2048, 3072, 4096)}
    V["d_best"], V["d_32"], V["d_128"] = f(max(d.values())), f(d[32]), f(d[128])
    V["d_min_frac"] = f"{min(v for n, v in d.items() if n >= 128) / max(d.values()):.0%}"
    V["d_peak_frac"] = f"{gf('speedup', op='dense', threads=1, impl='simd') / float(one('peaks', op='fma', threads=1, impl='simd')['gflops']):.0%}"
    blas = [gf("wset", op="blas", n=n) for n in (192, 512, 1024, 2048, 4096)]
    V["blas_lo"], V["blas_hi"] = f(min(blas)), f(max(blas))
    V["blas_x"] = f(gf("wset", op="blas", n=2048) / d[2048])
    V["d18_32"], V["d18_2048"] = f(gf("wset", op="dense", n=32, threads=18)), f(gf("wset", op="dense", n=2048, threads=18))
    rows = []
    for n in (256, 2048, 16384, 65536, 131072, 262144, 524288):
        cells = [n, f"{n * 256 / 2**20:g} MB" if n * 256 >= 2**20 else f"{n // 4} KB"]
        for s in ("uniform", "banded"):
            r = one("wset", op="sparse", struct=s, n=n, threads=1)
            cyc = float(r["cycles"]) / float(r["nnz"])
            cells += [f(r["gflops"]), f(cyc), f(float(r["instructions"]) / float(r["nnz"]))]
            V[f"ws_{s}_{n}"], V[f"cyc_{s}_{n}"] = f(r["gflops"]), f(cyc)
        cells += [f(gf("wset", op="sparse", struct="uniform", n=n, threads=18)), f(gf("wset", op="sparse", struct="banded", n=n, threads=18))]
        rows.append(cells)
    V["uni_drop"] = f(gf("wset", op="sparse", struct="uniform", n=256, threads=1) / gf("wset", op="sparse", struct="uniform", n=524288, threads=1))
    band = [gf("wset", op="sparse", struct="banded", n=1 << p, threads=1) for p in range(8, 20)]
    V["band_lo"], V["band_hi"] = f(min(band)), f(max(band))
    uni18 = {1 << p: gf("wset", op="sparse", struct="uniform", n=1 << p, threads=18) for p in range(8, 20)}
    V["uni18_best"], V["uni18_best_mb"] = f(max(uni18.values())), f"{max(uni18, key=uni18.get) * 256 // 2**20}"
    V["uni18_last"], V["band18_last"] = f(uni18[524288]), f(gf("wset", op="sparse", struct="banded", n=524288, threads=18))
    table("wset", "Table 6. CSR x dense with 32 nonzeros per row and k = 64. Cycles and instructions per nonzero are for one "
          "thread, from the per-thread counters.",
          ["n", "Size of B", "Uniform GFLOP/s", "cyc/nnz", "instr/nnz", "Banded GFLOP/s", "cyc/nnz", "instr/nnz",
           "Uniform, 18 T", "Banded, 18 T"], rows)


def roofline():
    cases = [("Dense GEMM, n = 2048", "breakeven", dict(op="dense", m=2048, n=2048, k=2048, density=1.0), "dense"),
             ("Dense, k = 1", "breakeven", dict(op="dense", m=2048, n=2048, k=1, density=1.0), "gemv"),
             ("CSR, n = 524288, uniform, k = 64", "wset", dict(op="sparse", n=524288, struct="uniform"), "uni"),
             ("CSR, n = 524288, banded, k = 64", "wset", dict(op="sparse", n=524288, struct="banded"), "band"),
             ("CSR SpMV, n = 16384, 1%", "speedup", dict(op="sparse", n=16384, k=1, density=0.01, impl="scalar", sched="dynamic"), "mv")]
    rows = []
    for label, exp, q, key in cases:
        cells = [label]
        for t in (1, 18):
            r = one(exp, threads=t, **q)
            m, n, k, nnz = int(r["m"]), int(r["n"]), int(r["k"]), float(r["nnz"])
            flops = float(r["flops"])
            if q["op"] == "dense":
                lo = hi = flops / (4 * (m * n + n * k + m * k))
            else:
                fixed = 8 * nnz + 8 * (m + 1) + 4 * m * k
                lo, hi = flops / (fixed + 4 * k * nnz), flops / (fixed + 4 * n * k)
            peak = float(one("peaks", op="fma", threads=t, impl="simd")["gflops"])
            bw = max(float(one("peaks", op=o, threads=t, size=1 << 28)["gbps"]) for o in ("read", "triad"))
            blo, bhi = min(peak, lo * bw), min(peak, hi * bw)
            perf = float(r["gflops"])
            V[f"rl_{key}_{t}"], V[f"rl_{key}_{t}_lo"], V[f"rl_{key}_{t}_hi"] = f(perf), f(blo), f(bhi)
            if t == 1:
                cells.append(f(lo) if lo == hi else f"{f(lo)} to {f(hi)}")
            cells += [f(blo) if lo == hi else f"{f(blo)} to {f(bhi)}", f(perf)]
        rows.append(cells)
    V["uni_gbps"] = f(float(one("wset", op="sparse", n=524288, struct="uniform", threads=1)["gflops"]) / float(rows[2][1].split()[0]))
    table("roofline", "Table 8. Roofline placement. Intensity (FLOP/byte) is a range for sparse cases: worst case reloads a row "
          "of B for every nonzero, best case loads B once. Roof = min(NEON peak, intensity x bandwidth), in GFLOP/s.",
          ["Case", "Intensity", "Roof, 1 T", "Measured, 1 T", "Roof, 18 T", "Measured, 18 T"], rows)


def tiling():
    rows = []
    for n, d, label in ((2048, 0.02, "n = 2048, 2%"), (32768, 0.002, "n = 32768, 0.2%")):
        vals = {w: gf("tiling", op="sparse", n=n, tile=w, impl="simd") for w in (4, 8, 16, 32, 64)}
        sc, col = gf("tiling", op="sparse", n=n, impl="scalar"), gf("tiling", op="sparse", n=n, impl="colmajor")
        for w, v in vals.items():
            V[f"tile_{n}_{w}"] = f(v)
        V[f"tile_{n}_32v4"] = f(vals[32] / vals[4])
        V[f"col_{n}"], V[f"sc_{n}"] = f(col), f(sc)
        V[f"col_{n}_x"], V[f"col_{n}_sx"] = f(vals[32] / col), f(sc / col)
        rows.append([label, *map(f, vals.values()), f(sc), f(col)])
    table("tiling", "Table 9. CSR x dense, k = 256, one thread (GFLOP/s). The column-major kernel does one scalar "
          "matrix-vector product per column.",
          ["Case", "Tile 4", "Tile 8", "Tile 16", "Tile 32", "Tile 64", "Scalar, row-major", "Column-major B, C"], rows)
    q = dict(op="dense", n=2048, impl="simd")
    sweep = [gf("tiling", kc=v, mc=192, **q) for v in (32, 64, 128, 256, 512, 1024, 2048)]
    sweep += [gf("tiling", mc=v, kc=256, **q) for v in (12, 48, 96, 384, 768, 2048)]
    V["kc_lo"], V["kc_hi"] = f(min(sweep)), f(max(sweep))
    for impl in ("simd", "scalar"):
        V[f"ikj_{impl}"] = f(gf("tiling", op="ikj", n=4096, impl=impl))
        V[f"blk_{impl}"] = f(gf("tiling", op="dense", n=4096, impl=impl, kc=256, mc=192))
        V[f"ikj_{impl}_x"] = f(gf("tiling", op="dense", n=4096, impl=impl, kc=256, mc=192) / gf("tiling", op="ikj", n=4096, impl=impl))
    V["ijk_256"], V["ijk_1024"] = f(gf("tiling", op="ijk", n=256)), f(gf("tiling", op="ijk", n=1024))


def structure():
    rows = []
    for s, label in (("uniform", "Uniform"), ("banded", "Banded"), ("block", "8 x 8 blocks"), ("skewed", "Skewed row lengths")):
        vals = [gf("structure", struct=s, threads=1)]
        vals += [gf("structure", struct=s, threads=18, sched=x) for x in ("rows", "nnz", "dynamic")]
        for key, v in zip(("1", "rows", "nnz", "dyn"), vals):
            V[f"st_{s}_{key}"] = f(v)
        rows.append([label, *map(f, vals), f"{f(vals[3] / vals[0])}x"])
    V["st_band_x1"] = f(gf("structure", struct="banded", threads=1) / gf("structure", struct="uniform", threads=1))
    V["st_band_x18"] = f(gf("structure", struct="banded", threads=18, sched="dynamic") / gf("structure", struct="uniform", threads=18, sched="dynamic"))
    V["st_skew_x"] = f(gf("structure", struct="skewed", threads=18, sched="dynamic") / gf("structure", struct="skewed", threads=18, sched="rows"))
    table("structure", "Table 10. Same nonzero count (about 4.2 million; n = 65536, k = 64), different placement (GFLOP/s).",
          ["Structure", "1 thread", "18 T, equal rows", "18 T, equal nnz", "18 T, dynamic by nnz", "Dynamic over 1 T"], rows)


def conversion():
    def am(m, k, t, d):
        return [r for r in AM if int(r["m"]) == m and int(r["k"]) == k and int(r["threads"]) == t and abs(float(r["density"]) - d) < 1e-9][0]

    def times(x):
        return x if x == "never" else f"{int(x):,}"

    rows = []
    for d in (0.001, 0.01, 0.05, 0.1, 0.2, 0.3):
        one_t = am(2048, 1, 1, d)
        cells = [pct(d), f(one_t["convert_ms"]), f(am(2048, 1, 18, d)["convert_ms"])]
        cells += [times(am(2048, k, 1, d)["multiplies"]) for k in (1, 16, 64, 256, 2048)]
        cells.append(times(am(2048, 256, 18, d)["multiplies"]))
        rows.append(cells)
    table("conversion", "Table 11. Dense to CSR conversion, n = 2048: time and the number of multiplications after which "
          "convert-then-CSR is cheaper than dense (\"never\": CSR is not faster at that density).",
          ["Density", "Convert ms, 1 T", "Convert ms, 18 T", "k=1", "k=16", "k=64", "k=256", "k=2048", "k=256, 18 T"], rows)
    a = am(2048, 1, 1, 0.01)
    # ratios from the unrounded medians
    dense = ns("breakeven", op="dense", m=2048, n=2048, k=1, threads=1, density=1.0)
    sparse = ns("breakeven", op="sparse", m=2048, n=2048, k=1, threads=1, density=0.01)
    conv = ns("conversion", m=2048, threads=1, density=0.01)
    V["ai_dense_ms"], V["ai_sparse_us"], V["ai_conv_ms"] = f(dense / 1e6), f(sparse / 1e3), f(conv / 1e6)
    V["ai_kernel_x"] = f(dense / sparse)
    V["ai_total_ms"] = f((conv + sparse) / 1e6)
    V["ai_loss_x"] = f((conv + sparse) / dense)
    V["ai_mult"] = a["multiplies"]
    V["am_k256_1pct"] = am(2048, 256, 1, 0.01)["multiplies"]
    V["am_k256_30pct"] = am(2048, 256, 1, 0.3)["multiplies"]
    V["conv_ratio_k1"] = f(a["convert_over_sparse"])
    V["conv_ratio_k256"] = f(am(2048, 256, 1, 0.01)["convert_over_sparse"])


def failure():
    ratios = {}
    for p in range(10, 20):
        n = 1 << p
        ratios[n] = gf("gather", n=n, impl="gather") / gf("gather", n=n, impl="scalar")
    V["gather_max"] = f"{max(ratios.values()):.2f}"
    V["gather_big_lo"] = f"{min(v for n, v in ratios.items() if n >= 32768):.2f}"
    V["gather_big_hi"] = f"{max(v for n, v in ratios.items() if n >= 32768):.2f}"
    V["spmv_incache"], V["spmv_out"] = f(gf("gather", n=4096, impl="scalar")), f(gf("gather", n=524288, impl="scalar"))
    rows = []
    for n in (16, 64, 128, 256, 512):
        cells = [n]
        for op in ("dense", "sparse"):
            a, b = ns("smallthreads", op=op, n=n, threads=1), ns("smallthreads", op=op, n=n, threads=18)
            cells += [f(a / 1000), f(b / 1000)]
            V[f"small_{op}_{n}"] = f(b / a) if b > a else f(a / b)
            V[f"small_{op}_{n}_t18"] = f(b / 1000)
        rows.append(cells)
    table("small", "Table 12. Time per multiply in microseconds for small problems (dense: n = m = k; CSR: 5%, k = 16).",
          ["n", "Dense, 1 T", "Dense, 18 T", "CSR, 1 T", "CSR, 18 T"], rows)


def host():
    """swap use and load range recorded by run_exp.py in the newest full session log"""
    logs = sorted(f for f in os.listdir(os.path.join(ROOT, "data", "raw")) if re.fullmatch(r"session_\d{8}_\d{6}\.log", f))
    text = open(os.path.join(ROOT, "data", "raw", logs[-1])).read()
    swap = [float(x) / 1024 for x in re.findall(r"used = ([\d.]+)M", text)]
    load = [float(x) for x in re.findall(r"load=([\d.]+)", text)]
    V["swap_gb"] = f"{min(swap):.0f}" if round(min(swap)) == round(max(swap)) else f"{min(swap):.0f} to {max(swap):.0f}"
    V["load_lo"], V["load_hi"] = f"{min(load):.1f}", f"{max(load):.1f}"
    stamps = re.findall(r"^(\S+) (?:start|end) ", text, flags=re.M)
    V["run_start"], V["run_end"] = stamps[0][11:16], stamps[-1][11:16]


def default_dynamic_gap():
    """Default dynamic (m = 2048) against matched 18-row dynamic (m = 1944), per row of A."""
    rows = list(csv.DictReader(open(os.path.join(ROOT, "data", "processed", "summary.csv"))))
    pick = lambda **kw: [r for r in rows if all(r[k] == v for k, v in kw.items())]
    same = dict(op="dense", impl="simd", n="2048", k="2048", threads="18", sched="dynamic")
    (a,), (b,) = pick(exp="speedup", m="2048", **same), pick(exp="sched", m="1944", block="18", **same)
    per_row = lambda r: float(r["cycles"]) / int(r["m"])
    V["dd_cyc"] = f"{100 * (per_row(a) / per_row(b) - 1):.0f}%"
    V["dd_busy"] = f"{100 * (1 - float(a['busy_cores']) / float(b['busy_cores'])):.0f}%"
    V["dd_ghz"] = f"{100 * (1 - float(a['ghz']) / float(b['ghz'])):.0f}%"


def main():
    default_dynamic_gap()
    host()
    peaks()
    speedup()
    sched()
    breakeven()
    wset()
    roofline()
    tiling()
    structure()
    conversion()
    failure()
    V["rows"], V["configs"] = f"{int(INFO['raw_rows']):,}", INFO["configs"]
    V["groups"], V["thermal_rows"] = INFO["checksum_groups"], INFO["thermal_rows"]
    log = open(os.path.join(ROOT, "data", "env", "test_kernels.log")).read()
    V["tests"] = f"{int(re.search(r'(\d+) checks, 0 failures', log).group(1)):,}"
    src = open(os.path.join(ROOT, "report_src", "REPORT.template.md"), encoding="utf-8").read()
    used = set()

    def sub(m):
        name = m.group(1)
        if name.startswith("table:"):
            used.add(name[6:])
            return T[name[6:]]
        if name not in V:
            raise SystemExit(f"template uses unknown value {name}")
        return str(V[name])

    out = re.sub(r"\{\{([^}]+)\}\}", sub, src)
    if set(T) - used:
        raise SystemExit(f"tables never used: {sorted(set(T) - used)}")
    bad = [i + 1 for i, line in enumerate(out.splitlines()) if "—" in line or "–" in line]
    if bad:
        raise SystemExit(f"en or em dash on lines {bad}")
    open(os.path.join(ROOT, "report_src", "REPORT.md"), "w", encoding="utf-8").write(out)
    print(f"wrote report_src/REPORT.md ({len(V)} values, {len(T)} tables)")


if __name__ == "__main__":
    main()
