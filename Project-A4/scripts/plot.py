#!/usr/bin/env python3
"""data/processed -> plots/*.png and *.pdf"""
import csv
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROC, OUT = os.path.join(ROOT, "data", "processed"), os.path.join(ROOT, "plots")
SIZES = {"16384": "N = 2^14", "131072": "N = 2^17", "1048576": "N = 2^20"}
BLUE, ORANGE, GREEN, GREY = "#1f77b4", "#d95f02", "#2ca02c", "#777777"
plt.rcParams.update({"font.size": 8, "axes.titlesize": 8.5, "axes.grid": True, "grid.alpha": 0.3, "legend.frameon": False, "savefig.dpi": 200})


def read(name):
    return list(csv.DictReader(open(os.path.join(PROC, name + ".csv"))))


def series(rows, **kw):
    pts = sorted((r for r in rows if all(r[k] == str(v) for k, v in kw.items())), key=lambda r: int(r["threads"]))
    return [int(r["threads"]) for r in pts], pts


def legend_below(fig, ax, ncol, height):
    h, l = ax.get_legend_handles_labels()
    fig.legend(h, l, loc="lower center", ncol=ncol)
    fig.tight_layout(rect=(0, height, 1, 1))


def save(fig, name):
    fig.savefig(os.path.join(OUT, name + ".png"))
    fig.savefig(os.path.join(OUT, name + ".pdf"))
    plt.close(fig)


def super_line(ax):
    ax.axvline(6, color=GREY, lw=0.8, ls=":")
    ax.set_xticks([1, 6, 12, 18])


def band(ax, x, pts, color, marker, label):
    ax.plot(x, [float(r["mops"]) for r in pts], marker=marker, ms=3.5, color=color, label=label)
    ax.fill_between(x, [float(r["q1"]) for r in pts], [float(r["q3"]) for r in pts], color=color, alpha=0.2, lw=0)


def scaling():
    S, I = read("scaling"), read("insert")
    fig, axes = plt.subplots(4, 3, figsize=(7, 7.4), sharex=True)
    for row, wl in enumerate(("lookup", "mixed", "update", "insert")):
        for col, n in enumerate(SIZES):
            ax = axes[row][col]
            data = I if wl == "insert" else S
            for locks, color, marker, label in (("1", BLUE, "o", "global mutex"), ("1024", ORANGE, "s", "1024 stripes")):
                kw = dict(wl=wl, n=n, locks=locks)
                if wl != "insert":
                    kw["nolock"] = 0
                x, pts = series(data, **kw)
                band(ax, x, pts, color, marker, label)
            if wl == "lookup":
                x, pts = series(S, wl=wl, n=n, nolock=1)
                band(ax, x, pts, GREEN, "^", "no lock (lookup only)")
            ax.set_yscale("log")
            ax.set_title(f"{wl}, {SIZES[n]}")
            super_line(ax)
            if col == 0:
                ax.set_ylabel("million ops/s")
            if row == 3:
                ax.set_xlabel("threads")
    legend_below(fig, axes[0][0], 3, 0.035)
    save(fig, "scaling")


def speedup():
    S, A = read("scaling"), read("amdahl")
    fig, axes = plt.subplots(1, 2, figsize=(7, 3.3), sharey=True)
    for ax, n in zip(axes, ("16384", "1048576")):
        x, cap = series(S, wl="lookup", n=n, nolock=1)
        capacity = [float(r["speedup"]) for r in cap]
        ax.plot(x, capacity, color=GREEN, marker="^", ms=3.5, label="no-lock lookup (capacity)")
        for wl, color, marker in (("lookup", BLUE, "o"), ("mixed", ORANGE, "s"), ("update", "#9467bd", "D")):
            x, pts = series(S, wl=wl, n=n, locks="1024", nolock=0)
            ax.plot(x, [float(r["speedup"]) for r in pts], color=color, marker=marker, ms=3.5, lw=0, label=f"striped {wl}")
            s = float([a for a in A if a["wl"] == wl and a["n"] == n and a["locks"] == "1024"][0]["s_upto6"])
            ax.plot(x, [1 / (s + (1 - s) / c) for c in capacity], color=color, lw=1, ls="--")
        ax.set_title(f"{SIZES[n]} (dashed: Amdahl fit to 1 to 6 threads)")
        super_line(ax)
        ax.set_xlabel("threads")
    axes[0].set_ylabel("speedup over 1 thread")
    legend_below(fig, axes[0], 4, 0.13)
    save(fig, "speedup")


def latency():
    L = read("latency")
    fig, axes = plt.subplots(1, 3, figsize=(7, 2.9), sharey=True)
    for ax, n in zip(axes, SIZES):
        for locks, color, label in (("1", BLUE, "global"), ("1024", ORANGE, "striped")):
            x, pts = series(L, wl="mixed", n=n, locks=locks)
            for q, ls, marker in (("lat_p50", "-", "o"), ("lat_p99", "--", "s")):
                ax.plot(x, [max(float(r[q]), 20.8) for r in pts], color=color, ls=ls, marker=marker, ms=3.5, label=f"{label} {q[4:]}")
        ax.set_yscale("log")
        ax.set_title(f"mixed, {SIZES[n]}")
        super_line(ax)
        ax.set_xlabel("threads")
    axes[0].set_ylabel("ns per operation")
    legend_below(fig, axes[0], 4, 0.1)
    save(fig, "latency")


def stripes():
    S = read("stripes")
    fig, axes = plt.subplots(1, 2, figsize=(7, 3.0))
    for n, color in (("16384", BLUE), ("1048576", ORANGE)):
        for t, ls, marker in (("6", "--", "o"), ("18", "-", "s")):
            for ax, exp, col in ((axes[0], "tput", "mops"), (axes[1], "contend", "contended_share")):
                pts = sorted((r for r in S if r["exp"] == exp and r["n"] == n and r["threads"] == t), key=lambda r: int(r["locks"]))
                x = [int(r["locks"]) for r in pts]
                y = [float(r[col]) for r in pts]
                if exp == "contend":
                    x, y = zip(*[(a, b) for a, b in zip(x, y) if b > 0])
                ax.plot(x, y, color=color, ls=ls, marker=marker, ms=3.5, label=f"{SIZES[n]}, {t} threads")
    axes[0].set_title("throughput, mixed (million ops/s)")
    axes[1].set_title("share of acquisitions that found the lock held")
    for ax in axes:
        ax.set_xscale("log", base=4)
        ax.set_yscale("log")
        ax.set_xlabel("stripes (1 = global mutex)")
        ax.set_xticks([1, 4, 16, 64, 256, 1024, 4096], ["1", "4", "16", "64", "256", "1024", "4096"])
        ax.minorticks_off()
    legend_below(fig, axes[0], 4, 0.1)
    save(fig, "stripes")


def fs():
    F = read("fs")
    fig, axes = plt.subplots(1, 2, figsize=(7, 3.0), sharey=True)
    colors = {"8": "#c0392b", "32": ORANGE, "64": GREEN, "128": BLUE, "256": GREY}
    marks = {"8": "o", "32": "s", "64": "^", "128": "D", "256": "x"}
    for ax, kind, title in ((axes[0], "rmw", "atomic fetch-add"), (axes[1], "plain", "relaxed load, then store")):
        for spacing, color in colors.items():
            x, pts = series(F, spacing=spacing, kind=kind)
            ax.plot(x, [float(r["ns_per_inc"]) for r in pts], color=color, marker=marks[spacing], ms=3.5, label=f"{spacing} B apart")
        ax.set_yscale("log")
        ax.set_title(title)
        super_line(ax)
        ax.set_xlabel("threads")
    axes[0].set_ylabel("ns per increment, per thread")
    legend_below(fig, axes[0], 5, 0.1)
    save(fig, "false_sharing")


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    for fn in (scaling, speedup, latency, stripes, fs):
        fn()
    print("plots written to", OUT)
