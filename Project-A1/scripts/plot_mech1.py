"""Mechanism 1 plots: latency curves, naive-vs-random (AI-resilience), TLB, bandwidth."""
import analyze
import plotlib as pl
from matplotlib.ticker import FuncFormatter


def series(prefix, value, groups, flt=None):
    rows = analyze.aggregate(analyze.load(prefix), value, groups)
    analyze.write_processed(prefix, rows)
    return [r for r in rows if r["n"] and (flt is None or flt(r))]


def latency_plots():
    rnd = series("chase_random", "ns_per_load", ["bytes"])
    nai = series("chase_naive", "ns_per_load", ["bytes"])
    for name, sets in (("mech1_latency_random", [("random single-cycle chase (corrected)", rnd, 1)]),
                       ("mech1_latency_naive_vs_random", [("naive sequential chase (flawed)", nai, 3),
                                                          ("random single-cycle chase (corrected)", rnd, 1)])):
        fig, ax = pl.new_ax()
        for label, rows, ci in sets:
            x = pl.col(rows, "bytes")
            pl.band(ax, x, pl.col(rows, "median"), pl.col(rows, "q1"), pl.col(rows, "q3"), label, pl.COLORS[ci], pl.col(rows, "min"))
        ax.set_xscale("log", base=2); ax.set_yscale("log")
        ax.xaxis.set_major_formatter(FuncFormatter(pl.fmt_bytes))
        ax.set_xlabel("Working set (bytes, one node per 128 B line)")
        ax.set_ylabel("Latency per dependent load (ns)")
        ax.set_title("Pointer-chase latency vs working set (median, IQR band, dotted = min)")
        pl.mark_bounds(ax)
        ax.legend(loc="center left", fontsize=8)
        pl.save(fig, name)


def tlb_plot():
    rows = series("chase_tlb", "ns_per_load", ["layout", "n_nodes"])
    fig = pl.new_ax()[0]; fig.clf(); fig.set_size_inches(11, 4.4)
    a1, a2 = fig.subplots(1, 2)
    med = {}
    for ci, (layout, lab) in enumerate((("packed", "packed lines"), ("paged_regular", "1 line per page, regular offsets (round 1)"),
                                        ("paged_rand", "1 line per page, random offsets"))):
        rs = sorted([r for r in rows if r["layout"] == layout], key=lambda r: int(r["n_nodes"]))
        med[layout] = {int(r["n_nodes"]): float(r["median"]) for r in rs}
        pl.band(a1, pl.col(rs, "n_nodes"), pl.col(rs, "median"), pl.col(rs, "q1"), pl.col(rs, "q3"), lab, pl.COLORS[ci])
    for ci, (layout, lab) in ((1, ("paged_regular", "regular offsets minus packed")), (2, ("paged_rand", "random offsets minus packed"))):
        xs = sorted(set(med[layout]) & set(med["packed"]))
        a2.plot(xs, [med[layout][x] - med["packed"][x] for x in xs], "o-", ms=3.5, color=pl.COLORS[ci], label=lab)
    for ax, yl, t in ((a1, "Latency per dependent load (ns)", "Same line count, three placements"),
                      (a2, "Added latency over packed (ns)", "Cost of spreading lines over pages")):
        ax.set_xscale("log", base=2); ax.grid(True, alpha=0.25); ax.set_ylabel(yl); ax.set_title(t); ax.legend(fontsize=8)
        ax.set_xlabel("Lines touched (= 16 KB pages when paged)")
    pl.save(fig, "mech1_tlb")


def bw_plot():
    rows = series("bw", "gbps", ["kernel_cfg", "bytes"])
    fig, ax = pl.new_ax()
    for ci, (k, lab) in enumerate((("read_seq", "read, sequential line order"), ("read_rand", "read, random line order"),
                                   ("triad", "triad (24 B per element)"))):
        rs = sorted([r for r in rows if r["kernel_cfg"] == k], key=lambda r: int(r["bytes"]))
        pl.band(ax, pl.col(rs, "bytes"), pl.col(rs, "median"), pl.col(rs, "q1"), pl.col(rs, "q3"), lab, pl.COLORS[ci])
    ax.set_xscale("log", base=2); ax.set_yscale("log")
    ax.xaxis.set_major_formatter(FuncFormatter(pl.fmt_bytes))
    ax.set_xlabel("Working set (bytes)")
    ax.set_ylabel("Bandwidth (GB/s)")
    ax.set_title("Single-thread bandwidth: same bytes, different line order")
    pl.mark_bounds(ax, (0, 3))
    ax.legend(fontsize=8)
    pl.save(fig, "mech1_bandwidth")


if __name__ == "__main__":
    latency_plots(); tlb_plot(); bw_plot()
