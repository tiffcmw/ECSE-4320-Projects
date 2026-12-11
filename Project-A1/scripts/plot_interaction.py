"""Interaction plots: scheduling placement x working set."""
import numpy as np
from matplotlib.ticker import FuncFormatter

import analyze
import plotlib as pl

LAB = {"S": "S: Super, full clock", "U": "U: QoS utility (control)", "H": "H: Performance, full clock",
       "B": "B: Performance, background policy"}
COL = {"S": pl.COLORS[0], "U": pl.COLORS[5], "H": pl.COLORS[2], "B": pl.COLORS[1]}


def curves(prefix, value, extra=()):
    rows = analyze.aggregate(analyze.load(prefix), value, ["cond", *extra, "bytes"])
    analyze.write_processed(prefix, rows)
    out = {}
    for r in rows:
        if r["n"]:
            out.setdefault((r["cond"],) + tuple(r[e] for e in extra), []).append(r)
    for k in out:
        out[k].sort(key=lambda r: int(r["bytes"]))
    return out


def fmt(ax):
    ax.set_xscale("log", base=2)
    ax.xaxis.set_major_formatter(FuncFormatter(pl.fmt_bytes))
    ax.grid(True, which="both", alpha=0.25)


def mark(ax):
    ymax = ax.get_ylim()[1]
    for b, t in ((64 * 1024, "Perf L1D"), (128 * 1024, "Super L1D"), (8 * 2 ** 20, "Perf L2"), (16 * 2 ** 20, "Super L2")):
        ax.axvline(b, color="gray", ls="--", lw=0.8)
        ax.text(b, ymax, " " + t, rotation=90, va="top", ha="right", fontsize=7, color="gray")


def latency():
    c = curves("inter_latency", "ns_per_load")
    fig = pl.new_ax()[0]; fig.clf(); fig.set_size_inches(9, 7)
    (a1, a2), (a3, a4) = fig.subplots(2, 2)
    base = {int(r["bytes"]): r for r in c[("S",)]}
    for cond in ("S", "U", "H", "B"):
        rs = c.get((cond,), [])
        if not rs:
            continue
        x = pl.col(rs, "bytes")
        pl.band(a1, x, pl.col(rs, "median"), pl.col(rs, "q1"), pl.col(rs, "q3"), LAB[cond], COL[cond])
        a3.plot(x, pl.col(rs, "cycles_per_load"), "o-", ms=3.5, color=COL[cond], label=LAB[cond])
        if cond != "S":
            both = [r for r in rs if int(r["bytes"]) in base]
            xb = pl.col(both, "bytes")
            a2.plot(xb, [float(r["median"]) / float(base[int(r["bytes"])]["median"]) for r in both], "o-", ms=3.5, color=COL[cond], label=f"{cond} / S")
            a4.plot(xb, [float(r["cycles_per_load"]) / float(base[int(r["bytes"])]["cycles_per_load"]) for r in both], "o-", ms=3.5, color=COL[cond], label=f"{cond} / S")
    for ax, yl, t, logy in ((a1, "Latency per load (ns)", "Latency in time", True),
                            (a2, "Latency ratio to S (ns)", "Time ratio (1 = no effect)", False),
                            (a3, "Latency per load (core cycles)", "Latency in core cycles", True),
                            (a4, "Latency ratio to S (cycles)", "Cycle ratio (clock removed)", False)):
        if logy:
            ax.set_yscale("log")
        else:
            ax.axhline(1, color="gray", lw=0.8)
        fmt(ax); ax.set_ylabel(yl); ax.set_title(t); ax.set_xlabel("Working set (bytes)"); ax.legend(fontsize=7)
    mark(a2); mark(a4)
    pl.save(fig, "inter_latency_tier")


def bandwidth():
    c = curves("inter_bw", "gbps", extra=("kernel_cfg",))
    fig = pl.new_ax()[0]; fig.clf(); axs = fig.subplots(1, 2); fig.set_size_inches(9, 3.7)
    for ax, k in zip(axs, ("read_seq", "read_rand")):
        for cond in ("S", "H", "B"):
            rs = c.get((cond, k), [])
            if rs:
                pl.band(ax, pl.col(rs, "bytes"), pl.col(rs, "median"), pl.col(rs, "q1"), pl.col(rs, "q3"), LAB[cond], COL[cond])
        fmt(ax); ax.set_xticks([16 * 1024 * 8 ** k for k in range(6)]); ax.set_yscale("log"); ax.set_xlabel("Working set (bytes)"); ax.set_ylabel("Bandwidth (GB/s)")
        ax.set_title({"read_seq": "Sequential line order", "read_rand": "Random line order"}[k]); ax.legend(fontsize=7)
    pl.save(fig, "inter_bandwidth_tier")


def per_thread():
    rows = [r for r in analyze.load("inter_18t") if r["throttled"] != "1"]
    for r in rows:
        r["ns"] = str(1000.0 / float(r["throughput_munits_s"]))
        s = float(r["super_share"])
        r["tier"] = "Super" if s >= 0.95 else "Performance" if s <= 0.05 else "mixed"
    fig, ax = pl.new_ax((8, 4.6))
    for tier, color in (("Super", pl.COLORS[0]), ("Performance", pl.COLORS[2]), ("mixed", pl.COLORS[5])):
        sub = [r for r in rows if r["tier"] == tier]
        if not sub:
            continue
        ax.scatter([int(r["bytes"]) for r in sub], [float(r["ns"]) for r in sub], s=5, color=color, alpha=0.2, lw=0)
        xs = sorted({int(r["bytes"]) for r in sub})
        ax.plot(xs, [np.median([float(r["ns"]) for r in sub if int(r["bytes"]) == b]) for b in xs], "o-", ms=3, color=color,
                label=f"thread-rep on {tier}" if tier != "mixed" else "migrated during rep")
    fmt(ax); ax.set_yscale("log"); ax.set_xlabel("Working set per thread (bytes)"); ax.set_ylabel("Latency per load (ns)")
    ax.set_title("18 plain threads, coloured by counted core tier"); ax.legend(fontsize=8)
    pl.save(fig, "inter_18threads")
    analyze.write_processed("inter_18t", analyze.aggregate(rows, "ns", ["tier", "bytes"]), name="inter_18t_ns")


if __name__ == "__main__":
    latency(); bandwidth(); per_thread()
