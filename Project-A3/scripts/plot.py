#!/usr/bin/env python3
"""data/processed -> plots/*.png and *.pdf. Figures are drawn at their printed width (7 in)."""
import csv
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter, NullLocator

from analyze import blocked_bloom_theory, unblocked_bloom_theory

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROC = os.path.join(ROOT, "data", "processed")
PLOTS = os.path.join(ROOT, "plots")
BLUE, ORANGE, GREEN, RED, GRAY = "#1f77b4", "#d95f02", "#2ca02c", "#c0392b", "#777777"
STYLE = {"bloom": (BLUE, "o", "blocked Bloom"), "xor": (ORANGE, "s", "XOR"), "cuckoo": (GREEN, "^", "cuckoo")}
GROUPS = {"A": dict(target=0.030, xor="5", cuckoo="8"), "B": dict(target=0.0076, xor="7", cuckoo="10"),
          "C": dict(target=0.00095, xor="10", cuckoo="13")}
plt.rcParams.update({"font.size": 9, "axes.grid": True, "grid.alpha": 0.3, "legend.fontsize": 8.5, "axes.titlesize": 9,
                     "figure.dpi": 100, "savefig.dpi": 200, "lines.markersize": 4.5, "lines.linewidth": 1.3})


def read(name):
    return list(csv.DictReader(open(os.path.join(PROC, name + ".csv"))))


def group_of(r, cal):
    if r["filter"].endswith("flat"):
        return None
    for g, p in GROUPS.items():
        if r["filter"] == "bloom":
            c = cal[p["target"]]
            if r["k"] == c["k"] and abs(float(r["bpk"]) - float(c["bpk"])) < 1e-3 and r["block"] == "512":
                return g
        elif r["w"] == p[r["filter"]] and (r["filter"] == "xor" or abs(float(r["load"]) - 0.95) < 1e-9):
            return g
    return None


def calib():
    return {float(r["target"]): r for r in read("calib")}


def plain(axis, fmt=lambda v: f"{v:g}"):
    axis.set_major_formatter(FuncFormatter(lambda v, _: fmt(v)))
    axis.set_minor_locator(NullLocator())


def save(fig, name):
    os.makedirs(PLOTS, exist_ok=True)
    fig.savefig(os.path.join(PLOTS, name + ".png"))
    fig.savefig(os.path.join(PLOTS, name + ".pdf"), metadata={"CreationDate": None})
    plt.close(fig)


def legend_below(fig, ax, ncol, height):
    handles, labels = ax.get_legend_handles_labels()
    fig.tight_layout(rect=(0, height, 1, 1))
    fig.legend(handles, labels, loc="lower center", ncol=ncol, frameon=False)


def space():
    F = read("fpr")
    n = "1000000"
    fig, (a, b) = plt.subplots(1, 2, figsize=(7, 3.5), sharey=True)
    # best k per bits-per-key for 512-bit blocks
    best = {}
    for r in F:
        if r["filter"] == "bloom" and r["n"] == n and r["block"] == "512" and float(r["bpk"]).is_integer():
            c = float(r["bpk"])
            if c not in best or float(r["fpr"]) < float(best[c]["fpr"]):
                best[c] = r
    pts = sorted(best.values(), key=lambda r: float(r["bpe"]))
    a.plot([float(r["bpe"]) for r in pts], [float(r["fpr"]) for r in pts], "o-", color=BLUE, label="blocked Bloom (best k)")
    for filt in ("xor", "cuckoo"):
        color, marker, label = STYLE[filt]
        pts = sorted((r for r in F if r["filter"] == filt and r["n"] == n and (filt == "xor" or float(r["load"]) == 0.95)),
                     key=lambda r: float(r["bpe"]))
        a.plot([float(r["bpe"]) for r in pts], [float(r["fpr"]) for r in pts], marker + "-", color=color, label=label)
    low = [r for r in F if r["filter"] == "cuckoo" and float(r["load"]) < 0.9]
    a.plot([float(r["bpe"]) for r in low], [float(r["fpr"]) for r in low], "^", color=GREEN, markerfacecolor="white",
           linestyle="none", label="cuckoo at load 0.5, 0.75")
    xs = [x / 4 for x in range(24, 89)]
    a.plot(xs, [min(unblocked_bloom_theory(x, k) for k in range(1, 20)) for x in xs], ":", color=GRAY, label="unblocked Bloom (formula)")
    a.set_title("Measured FPR against space")
    for block, color in ((256, RED), (512, BLUE), (1024, GREEN)):
        pts = sorted((r for r in F if r["filter"] == "bloom" and r["n"] == n and r["block"] == str(block) and float(r["bpk"]).is_integer()
                      and int(r["k"]) == max(1, round(float(r["bpk"]) * 0.6931) - 1)), key=lambda r: float(r["bpe"]))
        b.plot([float(r["bpe"]) for r in pts], [float(r["fpr"]) for r in pts], "o", color=color, label=f"{block}-bit blocks")
        b.plot([float(r["bpe"]) for r in pts], [blocked_bloom_theory(float(r["bpe"]), int(r["k"]), block) for r in pts], "-",
               color=color, linewidth=0.9)
    b.plot(xs, [min(unblocked_bloom_theory(x, k) for k in range(1, 20)) for x in xs], ":", color=GRAY)
    b.set_title("Block size (same bits and k; lines: model)")
    for ax in (a, b):
        ax.set_yscale("log")
        ax.set_xlim(4.5, 22)
        ax.set_ylim(8e-6, 0.15)
        ax.set_xlabel("Bits per entry")
    a.set_ylabel("False positive rate")
    h1, l1 = a.get_legend_handles_labels()
    h2, l2 = b.get_legend_handles_labels()
    fig.tight_layout(rect=(0, 0.2, 1, 1))
    fig.legend(h1 + h2, l1 + l2, loc="lower center", ncol=3, frameon=False)
    save(fig, "space")


def lookup():
    L, cal = read("lookup"), calib()
    sizes = ["1000000", "5000000", "10000000", "50000000"]
    fig, axes = plt.subplots(3, 4, figsize=(7, 5.6), sharex=True)
    for row, g in zip(axes, GROUPS):
        for ax, n in zip(row, sizes):
            for filt, (color, marker, label) in STYLE.items():
                pts = sorted((r for r in L if r["n"] == n and r["filter"] == filt and group_of(r, cal) == g), key=lambda r: int(r["share"]))
                x = [int(r["share"]) for r in pts]
                ax.plot(x, [float(r["mops"]) for r in pts], marker + "-", color=color, label=label)
                ax.fill_between(x, [1000 / float(r["ns_q3"]) for r in pts], [1000 / float(r["ns_q1"]) for r in pts], color=color,
                                alpha=0.2, linewidth=0)
            ax.set_ylim(0)
            ax.set_xticks([0, 50, 90])
            ax.set_title(f"group {g}, {int(n) // 1000000}M keys")
    for ax in axes[-1]:
        ax.set_xlabel("Negative lookups (%)")
    for ax in axes[:, 0]:
        ax.set_ylabel("Million lookups/s")
    legend_below(fig, axes[0][0], 3, 0.05)
    save(fig, "lookup")


def latency():
    L, cal = read("lookup"), calib()
    fig, axes = plt.subplots(1, 4, figsize=(7, 2.9))  # own y axis: 50M is far slower
    for ax, n in zip(axes, ["1000000", "5000000", "10000000", "50000000"]):
        for filt, (color, marker, label) in STYLE.items():
            pts = sorted((r for r in L if r["n"] == n and r["filter"] == filt and group_of(r, cal) == "B"), key=lambda r: int(r["share"]))
            x = [int(r["share"]) for r in pts]
            ax.plot(x, [float(r["lat_p50"]) for r in pts], marker + "-", color=color, label=f"{label} p50")
            ax.plot(x, [float(r["lat_p99"]) for r in pts], marker + "--", color=color, label=f"{label} p99", markerfacecolor="white")
        ax.set_title(f"{int(n) // 1000000}M keys")
        ax.set_xticks([0, 50, 90])
        ax.set_ylim(0)
        ax.set_xlabel("Negative (%)")
    axes[0].set_ylabel("ns per lookup (batches of 64)")
    legend_below(fig, axes[0], 3, 0.17)
    save(fig, "latency")


def dynamic():
    D = read("dyn")
    fig, axes = plt.subplots(2, 2, figsize=(7, 5.0), sharex=True)
    panels = [("insert_mops", "Insert (million/s)", True), ("delete_mops", "Delete (million/s)", False),
              ("kicks_mean", "Mean evictions per insert", True), ("failure_rate", "Failed inserts (fraction)", False)]
    for ax, (col, title, logy) in zip(axes.flat, panels):
        for w, color in (("8", RED), ("12", BLUE), ("16", GREEN)):
            for slots, style, mark in (("1048576", "-", "o"), ("16777216", "--", "s")):
                pts = sorted((r for r in D if r["slots"] == slots and r["w"] == w), key=lambda r: float(r["target_load"]))
                y = [float(r[col]) for r in pts]
                x = [float(r["target_load"]) for r in pts]
                if col == "kicks_mean":
                    x, y = zip(*[(a, b) for a, b in zip(x, y) if b > 0])
                ax.plot(x, y, mark + style, color=color, label=f"{w}-bit, {'1M' if slots == '1048576' else '16M'} slots", markersize=3.5)
        ax.set_title(title)
        if logy:
            ax.set_yscale("log")
            plain(ax.yaxis)
    for ax in axes[1]:
        ax.set_xlabel("Load factor")
    legend_below(fig, axes[0][0], 3, 0.1)
    save(fig, "dynamic")


def batch():
    B = read("batch")
    fig, (a, b) = plt.subplots(1, 2, figsize=(7, 2.8))
    for filt, (color, marker, label) in STYLE.items():
        pts = sorted((r for r in B if r["filter"] == filt), key=lambda r: int(r["batch"]))
        x = [int(r["batch"]) for r in pts]
        for ax, col in ((a, "lat_p50"), (b, "lat_p99")):
            ax.plot(x, [float(r[col]) for r in pts], marker + "-", color=color, label=label)
    for ax, title in ((a, "p50"), (b, "p99")):
        ax.set_xscale("log", base=2)
        ax.set_xticks([1, 4, 16, 64, 256])
        plain(ax.xaxis)
        ax.set_title(f"{title} of (batch time / batch size)")
        ax.set_xlabel("Lookups per timed batch")
        ax.set_ylim(0)
    a.set_ylabel("ns per lookup")
    top = max(a.get_ylim()[1], b.get_ylim()[1])
    a.set_ylim(0, top)
    b.set_ylim(0, top)
    legend_below(fig, a, 3, 0.09)
    save(fig, "batch")


if __name__ == "__main__":
    for f in (space, lookup, latency, dynamic, batch):
        f()
    print("plots written to", PLOTS)
