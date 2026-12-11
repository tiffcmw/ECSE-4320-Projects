#!/usr/bin/env python3
"""data/raw/*.csv -> data/processed/*.csv (medians, quartiles, break-even, amortization).

For each experiment only the newest full session is used. The script fails if two kernels that
multiplied the same operands disagree on the sum of the result."""
import csv
import glob
import math
import os
import re
import statistics
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw")
OUT = os.path.join(ROOT, "data", "processed")
KEY = ["exp", "op", "m", "n", "k", "density", "struct", "threads", "impl", "tile", "sched", "kc", "mc", "size", "block"]


def newest(exp):
    files = sorted(f for f in glob.glob(os.path.join(RAW, f"{exp}_*.csv"))
                   if re.fullmatch(rf"{exp}_\d{{8}}_\d{{6}}\.csv", os.path.basename(f)))
    return files[-1] if files else None


def load():
    rows, files = [], []
    for exp in ["peaks", "speedup", "breakeven", "wset", "tiling", "structure", "conversion", "gather", "smallthreads", "sched"]:
        f = newest(exp)
        if not f:
            raise SystemExit(f"no raw data for {exp}")
        files.append(os.path.basename(f))
        rows += list(csv.DictReader(open(f)))
    return rows, files


def quart(v):
    if len(v) < 2:
        return v[0], v[0]
    q = statistics.quantiles(v, n=4, method="inclusive")
    return q[0], q[2]


def check_products(rows):
    """Dense, sparse, BLAS and unblocked kernels on the same operands must give the same C."""
    groups = defaultdict(list)
    for r in rows:
        if r["op"] in ("dense", "sparse", "ikj", "ijk", "blas"):
            # a density-1 dense job has its own A; operands are identified by A's parameters and k
            groups[(r["m"], r["n"], r["k"], r["density"], r["struct"])].append(float(r["checksum"]))
    worst, compared = 0.0, 0
    for g, v in groups.items():
        spread = (max(v) - min(v)) / max(abs(max(v)), 1e-30)
        worst = max(worst, spread)
        compared += len(v)
        if spread > 2e-5:
            raise SystemExit(f"checksum mismatch {g}: spread {spread:.2e}")
    return len(groups), compared, worst


def summarize(rows):
    groups = defaultdict(list)
    for r in rows:
        groups[tuple(r[k] for k in KEY)].append(r)
    out = []
    for key, g in groups.items():
        s = dict(zip(KEY, key))
        ns = [float(r["ns"]) for r in g]
        med = statistics.median(ns)
        q1, q3 = quart(ns)
        med_of = lambda name: statistics.median(float(r[name]) for r in g)
        flops, bytes_ = float(g[0]["flops"]), float(g[0]["bytes"])
        s.update(samples=len(g), nnz=g[0]["nnz"], ns=f"{med:.1f}", ns_q1=f"{q1:.1f}", ns_q3=f"{q3:.1f}",
                 flops=f"{flops:.8g}", gflops=f"{flops / med:.4g}" if flops else "",
                 gbps=f"{bytes_ / med:.4g}" if bytes_ else "",
                 cycles=f"{med_of('cycles'):.6g}", instructions=f"{med_of('instructions'):.6g}",
                 super_share=f"{med_of('super_share'):.3f}",
                 ghz=f"{med_of('cycles') / med_of('cpu_ns'):.3f}" if med_of("cpu_ns") > 0 else "",
                 busy_cores=f"{med_of('cpu_ns') / med:.2f}",
                 thermal=str(max(int(r["thermal"]) for r in g)))
        out.append(s)
    return out


def write(name, rows):
    with open(os.path.join(OUT, name + ".csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def crossover(points, dense_ns):
    """First density at which sparse time reaches dense time, log-log interpolated.
    points = [(density, sparse_ns)] ascending. Returns (value, kind)."""
    prev = None
    for d, t in points:
        if t >= dense_ns:
            if prev is None:
                return d, "below"
            d0, t0 = prev
            f = (math.log(dense_ns) - math.log(t0)) / (math.log(t) - math.log(t0))
            return math.exp(math.log(d0) + f * (math.log(d) - math.log(d0))), "crossed"
        prev = (d, t)
    return points[-1][0], "above"


def breakeven(summary):
    rows = [r for r in summary if r["exp"] == "breakeven"]
    shapes = sorted({(int(r["m"]), int(r["n"]), int(r["k"]), int(r["threads"])) for r in rows if r["op"] == "sparse"})
    out = []
    for m, n, k, t in shapes:
        sel = [r for r in rows if (int(r["m"]), int(r["n"]), int(r["k"]), int(r["threads"])) == (m, n, k, t)]
        dense = [r for r in sel if r["op"] == "dense" and float(r["density"]) == 1.0][0]
        pts = sorted((float(r["density"]), float(r["ns"])) for r in sel if r["op"] == "sparse")
        value, kind = crossover(pts, float(dense["ns"]))
        out.append(dict(m=m, n=n, k=k, threads=t, dense_ms=f"{float(dense['ns']) / 1e6:.4g}", breakeven=f"{value:.4g}", kind=kind))
    return out


def amortization(summary, thread_counts=(1, 18)):
    """Number of multiplications after which converting to CSR has paid for itself."""
    be = [r for r in summary if r["exp"] == "breakeven"]
    conv = [r for r in summary if r["exp"] == "conversion"]
    out = []
    for c in conv:
        m, n, t, d = c["m"], c["n"], c["threads"], c["density"]
        ks = sorted({int(r["k"]) for r in be if r["m"] == m and r["n"] == n})
        for k in ks:
            sel = [r for r in be if r["m"] == m and r["n"] == n and r["k"] == str(k) and r["threads"] == t]
            sp = [r for r in sel if r["op"] == "sparse" and r["density"] == d]
            de = [r for r in sel if r["op"] == "dense" and float(r["density"]) == 1.0]
            if not sp or not de:
                continue
            gain = float(de[0]["ns"]) - float(sp[0]["ns"])
            ct = float(c["ns"])
            out.append(dict(m=m, n=n, k=k, threads=t, density=d, convert_ms=f"{ct / 1e6:.4g}",
                            dense_ms=f"{float(de[0]['ns']) / 1e6:.4g}", sparse_ms=f"{float(sp[0]['ns']) / 1e6:.4g}",
                            multiplies=str(max(1, math.ceil(ct / gain))) if gain > 0 else "never",
                            convert_over_sparse=f"{ct / float(sp[0]['ns']):.3g}"))
    return sorted(out, key=lambda r: (int(r["m"]), int(r["k"]), int(r["threads"]), float(r["density"])))


def main():
    os.makedirs(OUT, exist_ok=True)
    rows, files = load()
    groups, compared, worst = check_products(rows)
    summary = summarize(rows)
    write("summary", summary)
    write("breakeven", breakeven(summary))
    write("amortization", amortization(summary))
    write("run_info", [dict(raw_rows=len(rows), configs=len(summary), checksum_groups=groups, checksum_rows=compared,
                            checksum_worst_spread=f"{worst:.2e}",
                            thermal_rows=sum(int(r["thermal"]) > 0 for r in rows), files=" ".join(files))])
    print(f"{len(rows)} rows, {len(summary)} configurations, {groups} operand sets agree (worst spread {worst:.1e})")


if __name__ == "__main__":
    main()
