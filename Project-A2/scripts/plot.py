#!/usr/bin/env python3
"""data/processed -> plots/*.png and *.pdf"""
import csv
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter, NullLocator

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROC = os.path.join(ROOT, "data", "processed")
PLOTS = os.path.join(ROOT, "plots")
THREADS = [1, 2, 4, 6, 8, 12, 18]
BLUE, ORANGE, GREEN, RED, PURPLE, GRAY = "#1f77b4", "#d95f02", "#2ca02c", "#c0392b", "#7b52ab", "#777777"
plt.rcParams.update({"font.size": 8.5, "axes.grid": True, "grid.alpha": 0.3, "legend.fontsize": 7.5,
                     "axes.titlesize": 9, "figure.dpi": 100, "savefig.dpi": 200, "lines.markersize": 3.5, "lines.linewidth": 1.2})


def read(name):
    return list(csv.DictReader(open(os.path.join(PROC, name + ".csv"))))


S = read("summary")


def sel(exp, **kw):
    def ok(r):
        for k, v in kw.items():
            if isinstance(v, str):
                if r[k] != v:
                    return False
            elif abs(float(r[k]) - v) > 1e-9 * max(1, abs(v)) + 1e-7:
                return False
        return True
    return [r for r in S if r["exp"] == exp and ok(r)]


def one(exp, **kw):
    rows = sel(exp, **kw)
    if len(rows) != 1:
        raise SystemExit(f"{exp} {kw}: {len(rows)} matches")
    return rows[0]


def series(ax, rows, x, y="gflops", **style):
    """median line with interquartile band; y='ms' for time"""
    rows = sorted(rows, key=lambda r: float(x(r)))
    xs = [float(x(r)) for r in rows]
    if y == "ms":
        mid = [float(r["ns"]) / 1e6 for r in rows]
        lo = [float(r["ns_q1"]) / 1e6 for r in rows]
        hi = [float(r["ns_q3"]) / 1e6 for r in rows]
    else:
        mid = [float(r["gflops"]) for r in rows]
        lo = [float(r["flops"]) / float(r["ns_q3"]) for r in rows]
        hi = [float(r["flops"]) / float(r["ns_q1"]) for r in rows]
    line, = ax.plot(xs, mid, **style)
    ax.fill_between(xs, lo, hi, color=line.get_color(), alpha=0.2, linewidth=0)


def save(fig, name):
    os.makedirs(PLOTS, exist_ok=True)
    fig.tight_layout()
    fig.savefig(os.path.join(PLOTS, name + ".png"))
    fig.savefig(os.path.join(PLOTS, name + ".pdf"), metadata={"CreationDate": None})
    plt.close(fig)


def plain(axis, fmt=lambda v: f"{v:g}"):
    axis.set_major_formatter(FuncFormatter(lambda v, _: fmt(v)))
    axis.set_minor_locator(NullLocator())


def speedup():
    cases = [("dense", 2048, 2048, 1.0, "Dense, n = k = 2048"), ("sparse", 2048, 256, 0.05, "CSR, n = 2048, k = 256, 5%"),
             ("sparse", 16384, 256, 0.01, "CSR, n = 16384, k = 256, 1%"), ("sparse", 16384, 1, 0.01, "CSR SpMV, n = 16384, 1%")]
    fig, axes = plt.subplots(1, 4, figsize=(10, 2.7))
    for ax, (op, n, k, d, title) in zip(axes, cases):
        base = float(one("speedup", op=op, n=n, k=k, density=d, threads=1, impl="scalar")["ns"])
        vec = "gather" if k == 1 else "simd"
        for impl, color, label in (("scalar", GRAY, "scalar"), (vec, BLUE, "NEON gather" if k == 1 else "NEON")):
            pts = [one("speedup", op=op, n=n, k=k, density=d, threads=t, impl=impl, sched="dynamic") for t in THREADS]
            ax.plot(THREADS, [base / float(p["ns"]) for p in pts], "o-", color=color, label=label)
        stat = sel("speedup", op=op, n=n, k=k, density=d, threads=18, sched="rows")[0]
        ax.plot([18], [base / float(stat["ns"])], "x", color=RED, markersize=7, label="equal rows, 18 T")
        ax.set_title(title)
        ax.set_xlabel("Threads")
        ax.set_xticks(THREADS)
        ax.legend()
    axes[0].set_ylabel("Speedup over 1 thread scalar")
    save(fig, "speedup")


def breakeven():
    shapes = [(2048, 2048, 1), (2048, 2048, 16), (2048, 2048, 256), (2048, 2048, 2048)]
    be = read("breakeven")
    fig, axes = plt.subplots(2, 4, figsize=(10, 4.9), sharex=True)
    for row, t in zip(axes, [1, 18]):
        for ax, (m, n, k) in zip(row, shapes):
            sp = sel("breakeven", op="sparse", m=m, n=n, k=k, threads=t)
            series(ax, sp, lambda r: float(r["density"]) * 100, y="ms", marker="o", color=ORANGE, label="CSR")
            de = float(one("breakeven", op="dense", m=m, n=n, k=k, threads=t, density=1.0)["ns"]) / 1e6
            ax.axhline(de, color=BLUE, label="dense")
            b = [r for r in be if (int(r["m"]), int(r["n"]), int(r["k"]), int(r["threads"])) == (m, n, k, t)][0]
            if b["kind"] == "crossed":
                x = float(b["breakeven"]) * 100
                ax.axvline(x, color=GRAY, linestyle="--", linewidth=0.8)
                ax.text(x * 0.9, de, f"{x:.2g}%", ha="right", va="bottom", fontsize=7.5)
            ax.set_xscale("log")
            ax.set_yscale("log")
            plain(ax.xaxis)
            ax.set_xticks([0.1, 1, 10, 50])
            ax.set_title(f"k = {k}, {t} thread" + ("s" if t > 1 else ""))
            ax.legend(loc="upper left")
    for ax in axes[1]:
        ax.set_xlabel("Density of A (%)")
    for ax in axes[:, 0]:
        ax.set_ylabel("Time per multiply (ms)")
    save(fig, "breakeven")


def wset():
    fig, (a, b) = plt.subplots(1, 2, figsize=(10, 3.2))
    dims = lambda r: float(r["n"])
    series(a, sel("wset", op="dense", threads=1, impl="simd"), dims, marker="o", color=BLUE, label="blocked NEON, 1 T")
    series(a, sel("wset", op="dense", threads=18), dims, marker="o", color=GREEN, label="blocked NEON, 18 T")
    series(a, sel("wset", op="dense", threads=1, impl="scalar"), dims, marker="o", color=GRAY, label="blocked scalar, 1 T")
    series(a, sel("wset", op="blas"), dims, marker="s", color=PURPLE, linestyle=":", label="Accelerate (1 thread)")
    a.set_title("Dense GEMM, n = m = k")
    a.set_xlabel("n")
    for s, color in (("uniform", ORANGE), ("banded", BLUE)):
        for t, style in ((1, "-"), (18, "--")):
            series(b, sel("wset", op="sparse", struct=s, threads=t), lambda r: float(r["n"]) * 256, marker="o",
                   color=color, linestyle=style, label=f"{s}, {t} T")
    for size, label in ((128 << 10, "L1D"), (16 << 20, "Super L2")):
        b.axvline(size, color=GRAY, linestyle=":", linewidth=0.8)
        b.text(size, 0.98, label, transform=b.get_xaxis_transform(), rotation=90, va="top", ha="right", fontsize=7, color=GRAY)
    b.set_title("CSR x dense, 32 nonzeros per row, k = 64")
    b.set_xlabel("Size of B (bytes) = 256 n")
    for ax in (a, b):
        ax.set_xscale("log", base=2)
        ax.set_yscale("log")
        ax.set_ylabel("GFLOP/s")
        plain(ax.yaxis)
        ax.legend()
    a.set_ylim(top=a.get_ylim()[1] * 2)
    plain(a.xaxis, lambda v: f"{v:.0f}")
    a.set_xticks([32, 128, 512, 2048])
    plain(b.xaxis, lambda v: f"{v / 2**20:g} MB" if v >= 2**20 else f"{v / 1024:g} KB")
    b.set_xticks([1 << p for p in (16, 19, 22, 25, 27)])
    save(fig, "wset")


def roofline_points():
    """(label, threads, gflops, ai_low, ai_high, marker, color)"""
    out = []
    for t in (1, 18):
        r = one("breakeven", op="dense", m=2048, n=2048, k=2048, threads=t, density=1.0)
        ai = 2 * 2048**3 / (4 * 3 * 2048**2)
        out.append(("dense n=2048", t, float(r["gflops"]), ai, ai, "o", BLUE))
        r = one("breakeven", op="dense", m=2048, n=2048, k=1, threads=t, density=1.0)
        ai = 2 * 2048**2 / (4 * (2048**2 + 2 * 2048))
        out.append(("dense k=1", t, float(r["gflops"]), ai, ai, "s", BLUE))
        for label, exp, m, k, extra, marker, color in (
                ("CSR k=2048, 1%", "breakeven", 2048, 2048, dict(density=0.01), "^", GREEN),
                ("CSR n=524288 uniform", "wset", 524288, 64, dict(struct="uniform"), "D", ORANGE),
                ("CSR n=524288 banded", "wset", 524288, 64, dict(struct="banded"), "v", PURPLE),
                ("CSR SpMV n=16384, 1%", "speedup", 16384, 1, dict(density=0.01), "P", RED)):
            if exp == "speedup":
                extra = dict(extra, impl="scalar", sched="dynamic")
            r = one(exp, op="sparse", m=m, n=m, k=k, threads=t, **extra)
            nnz = float(r["nnz"])
            fixed = 8 * nnz + 8 * (m + 1) + 4 * m * k
            flops = 2 * nnz * k
            lo, hi = flops / (fixed + 4 * k * nnz), flops / (fixed + 4 * m * k)
            out.append((label, t, float(r["gflops"]), lo, hi, marker, color))
    return out


def roofs(t):
    peak = float(one("peaks", op="fma", threads=t, impl="simd")["gflops"])
    scalar = float(one("peaks", op="fma", threads=t, impl="scalar")["gflops"])
    # the memory roof is the best DRAM rate any of the two kernels reached
    bw = max(float(one("peaks", op=op, threads=t, size=1 << 28)["gbps"]) for op in ("read", "triad"))
    return peak, scalar, bw


def roofline():
    # drawn at the printed width (no downscaling), with one legend below both panels
    with plt.rc_context({"font.size": 10, "axes.titlesize": 10, "legend.fontsize": 9}):
        fig, axes = plt.subplots(1, 2, figsize=(7.0, 4.9), sharey=True)
        pts = roofline_points()
        for ax, t in zip(axes, (1, 18)):
            peak, scalar, bw = roofs(t)
            xs = [2**(i / 8) for i in range(-32, 76)]
            ax.plot(xs, [min(peak, x * bw) for x in xs], color="black", label="DRAM and NEON roof")
            ax.plot(xs, [min(scalar, x * bw) for x in xs], color=GRAY, linestyle="--", label="scalar roof")
            for label, th, perf, lo, hi, marker, color in pts:
                if th != t:
                    continue
                # dense k=1 sits under a sparse marker at 18 threads: draw it on top
                top = 5 if label == "dense k=1" else 3
                if hi > lo:  # sparse: filled = best-case intensity, hollow = worst case
                    ax.plot([lo, hi], [perf, perf], color=color, linewidth=1.1)
                    ax.plot([lo], [perf], marker, color=color, markersize=8, markerfacecolor="white", zorder=top)
                ax.plot([hi], [perf], marker, color=color, markersize=5 if top == 5 else 8, linestyle="none",
                        label=label, zorder=top)
            ax.set_xscale("log", base=2)
            ax.set_yscale("log")
            ax.set_title(f"{t} thread{'s' if t > 1 else ''}\nroof: {peak:,.0f} GFLOP/s, {bw:.0f} GB/s")
            plain(ax.xaxis)
            ax.set_xticks([0.125, 1, 8, 64, 512])
            ax.set_ylim(4, 3000)
            plain(ax.yaxis, lambda v: f"{v:,.0f}")
        axes[0].set_ylabel("GFLOP/s")
        handles, labels = axes[0].get_legend_handles_labels()
        fig.tight_layout(rect=(0, 0.25, 1, 1))
        fig.text(0.5, 0.225, "Arithmetic intensity (FLOP/byte). Sparse: hollow = worst case, filled = best case",
                 ha="center", va="center")
        fig.legend(handles, labels, loc="lower center", ncol=2, frameon=False)
        os.makedirs(PLOTS, exist_ok=True)
        fig.savefig(os.path.join(PLOTS, "roofline.png"))
        fig.savefig(os.path.join(PLOTS, "roofline.pdf"), metadata={"CreationDate": None})
        plt.close(fig)


def tiling():
    fig, (a, b, c) = plt.subplots(1, 3, figsize=(10, 2.8))
    tiles = [4, 8, 16, 32, 64]
    for n, color, d in ((2048, BLUE, 0.02), (32768, ORANGE, 0.002)):
        pts = [one("tiling", op="sparse", n=n, tile=w, impl="simd") for w in tiles]
        series(a, pts, lambda r: float(r["tile"]), marker="o", color=color, label=f"n = {n}")
        for impl, style in (("scalar", "--"), ("colmajor", ":")):
            r = one("tiling", op="sparse", n=n, impl=impl)
            a.axhline(float(r["gflops"]), color=color, linestyle=style, linewidth=0.9)
    a.set_title("CSR, k = 256, 1 thread")
    a.set_xlabel("Tile width (columns); dashed scalar, dotted col-major")
    a.set_xscale("log", base=2)
    a.set_xticks(tiles)
    plain(a.xaxis)
    a.set_ylim(0)
    a.legend(loc="lower right")
    kcs, mcs = [32, 64, 128, 256, 512, 1024, 2048], [12, 48, 96, 192, 384, 768, 2048]
    series(b, [one("tiling", op="dense", n=2048, impl="simd", kc=v, mc=192) for v in kcs], lambda r: float(r["kc"]),
           marker="o", color=BLUE, label="kc varied (mc = 192)")
    series(b, [one("tiling", op="dense", n=2048, impl="simd", mc=v, kc=256) for v in mcs], lambda r: float(r["mc"]),
           marker="s", color=GREEN, label="mc varied (kc = 256)")
    b.set_title("Dense blocking, n = 2048")
    b.set_xlabel("Block size")
    b.set_xscale("log", base=2)
    b.set_xticks([16, 64, 256, 1024])
    plain(b.xaxis)
    b.set_ylim(0)
    b.legend(loc="lower center")
    for op, impl, color, style, label in (("dense", "simd", BLUE, "-", "blocked NEON"), ("ikj", "simd", ORANGE, "-", "i-k-j NEON"),
                                          ("dense", "scalar", BLUE, "--", "blocked scalar"), ("ikj", "scalar", ORANGE, "--", "i-k-j scalar"),
                                          ("ijk", "scalar", RED, ":", "i-j-k scalar")):
        series(c, sel("tiling", op=op, impl=impl, kc=256, mc=192), lambda r: float(r["n"]), marker="o", color=color,
               linestyle=style, label=label)
    c.set_title("Blocked against unblocked")
    c.set_xlabel("n")
    c.set_xscale("log", base=2)
    c.set_yscale("log")
    c.set_xticks([256, 1024, 4096])
    plain(c.xaxis, lambda v: f"{v:.0f}")
    plain(c.yaxis)
    c.set_yticks([1, 3, 10, 30, 100])
    c.legend(fontsize=6.5)
    a.set_ylabel("GFLOP/s")
    save(fig, "tiling")


def structure():
    names = ["uniform", "banded", "block", "skewed"]
    bars = [("1 thread", 1, "dynamic", GRAY), ("18 T, equal rows", 18, "rows", RED),
            ("18 T, equal nnz", 18, "nnz", ORANGE), ("18 T, dynamic", 18, "dynamic", BLUE)]
    fig, ax = plt.subplots(figsize=(7, 2.7))
    for i, (label, t, s, color) in enumerate(bars):
        vals = [float(one("structure", struct=n, threads=t, sched=s)["gflops"]) for n in names]
        ax.bar([x + (i - 1.5) * 0.2 for x in range(4)], vals, 0.2, color=color, label=label)
    ax.set_xticks(range(4), ["uniform", "banded", "8x8 blocks", "skewed rows"])
    ax.set_ylabel("GFLOP/s")
    ax.set_title("Equal nnz, n = 65536, 64 per row on average, k = 64")
    ax.legend(ncol=2)
    save(fig, "structure")


def conversion():
    am = read("amortization")
    fig, (a, b) = plt.subplots(1, 2, figsize=(9, 2.9))
    for t, style in ((1, "-"), (18, "--")):
        for m, color in ((2048, BLUE), (8192, ORANGE)):
            series(a, sel("conversion", m=m, threads=t), lambda r: float(r["density"]) * 100, y="ms", marker="o",
                   color=color, linestyle=style, label=f"n = {m}, {t} T")
    a.set_title("Dense to CSR conversion time")
    a.set_ylabel("ms")
    for k, color in ((1, RED), (16, ORANGE), (64, GREEN), (256, BLUE), (2048, PURPLE)):
        pts = [(float(r["density"]) * 100, int(r["multiplies"])) for r in am
               if r["m"] == "2048" and r["n"] == "2048" and r["k"] == str(k) and r["threads"] == "1" and r["multiplies"] != "never"]
        b.plot(*zip(*pts), "o-", color=color, label=f"k = {k}")
    b.set_title("Multiplies needed to repay conversion (n = 2048, 1 T)")
    b.set_ylabel("multiplies")
    for ax in (a, b):
        ax.set_xscale("log")
        ax.set_yscale("log")
        ax.set_xlabel("Density (%); a line stops where CSR is never faster")
        plain(ax.xaxis)
        plain(ax.yaxis)
        ax.set_xticks([0.1, 1, 10, 50])
        ax.legend()
    a.set_xlabel("Density (%)")
    save(fig, "conversion")


def failure():
    fig, (a, b) = plt.subplots(1, 2, figsize=(9, 2.8))
    for impl, color, label in (("scalar", GRAY, "scalar, 4 accumulators"), ("gather", BLUE, "NEON with lane loads")):
        series(a, sel("gather", impl=impl), lambda r: float(r["n"]), marker="o", color=color, label=label)
    a.set_title("SpMV, 64 nonzeros per row, 1 thread")
    a.set_xlabel("n")
    a.set_ylabel("GFLOP/s")
    a.set_ylim(0)
    for t, color in ((1, GRAY), (18, BLUE)):
        series(b, sel("smallthreads", op="dense", threads=t), lambda r: float(r["n"]), marker="o", color=color,
               label=f"dense, {t} T")
        series(b, sel("smallthreads", op="sparse", threads=t), lambda r: float(r["n"]), marker="^", color=color,
               linestyle="--", label=f"CSR 5%, k = 16, {t} T")
    b.set_title("Small problems: threading overhead")
    b.set_xlabel("n")
    b.set_yscale("log")
    plain(b.yaxis)
    for ax in (a, b):
        ax.set_xscale("log", base=2)
        plain(ax.xaxis, lambda v: f"{v:.0f}" if v < 1024 else f"{v / 1024:.0f}K")
        ax.legend(fontsize=6.8)
    save(fig, "failure")


if __name__ == "__main__":
    for f in (speedup, breakeven, wset, roofline, tiling, structure, conversion, failure):
        f()
    print("plots written to", PLOTS)
