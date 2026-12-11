"""AI-resilience diagnostic plot: sequential and random order over the same nodes, by node spacing."""
import csv

import plotlib as pl
from matplotlib.ticker import FuncFormatter

rows = [r for r in csv.DictReader(open(f"{pl.PROCESSED}/chase_diag.csv")) if r["n"] != "0"]
fig, ax = pl.new_ax((7.5, 4.6))
for design, label, color in (("random", "random single-cycle order", pl.COLORS[1]),
                             ("seq", "sequential order (naive)", pl.COLORS[3])):
    sel = sorted([r for r in rows if r["design"] == design], key=lambda r: int(r["stride"]))
    pl.band(ax, pl.col(sel, "stride"), pl.col(sel, "median"), pl.col(sel, "q1"), pl.col(sel, "q3"), label, color)
ax.set_xscale("log", base=2); ax.set_yscale("log")
ax.xaxis.set_major_formatter(FuncFormatter(pl.fmt_bytes))
ax.set_xlabel("Node spacing / stride (bytes)"); ax.set_ylabel("Latency per dependent load (ns)")
ax.set_title("Same nodes, two visiting orders (1 GB buffer)")
ax.legend(fontsize=8, loc="lower right")
pl.save(fig, "ai_resilience_stride_diag")
