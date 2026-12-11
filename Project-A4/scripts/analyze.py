#!/usr/bin/env python3
"""data/raw -> data/processed. Uses the newest session of each experiment and stops if any run
failed its table invariants. Medians over repetitions; q1 and q3 are the quartiles."""
import csv
import glob
import os
import statistics as st
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW, OUT = os.path.join(ROOT, "data", "raw"), os.path.join(ROOT, "data", "processed")
EXPERIMENTS = ["scaling", "insert", "latency", "stripes", "fs", "padding", "sizecount", "growth", "alloc"]
INFO = defaultdict(int)


def load(name):
    files = sorted(glob.glob(os.path.join(RAW, name + "_2*.csv")))
    if not files:
        raise SystemExit(f"no raw data for {name}")
    rows = list(csv.DictReader(open(files[-1])))
    INFO["raw_rows"] += len(rows)
    INFO["thermal_rows"] += sum(r["thermal"] != "0" for r in rows)
    if any(r["check"] != "0" for r in rows):
        raise SystemExit(f"{name}: a run failed its table checks")
    return rows


def write(name, rows):
    with open(os.path.join(OUT, name + ".csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def summarize(rows, keys):
    groups = defaultdict(list)
    for r in rows:
        groups[tuple(r[k] for k in keys)].append(r)
    out = []
    for key, g in sorted(groups.items(), key=lambda kv: [int(x) if x.isdigit() else x for x in kv[0]].__repr__()):
        mops = sorted(float(r["mops"]) for r in g)
        q = st.quantiles(mops, n=4, method="inclusive") if len(mops) > 1 else [mops[0]] * 3
        med = lambda c: st.median(float(r[c]) for r in g)
        supers = [[float(x) for x in r["thread_super"].split(";")] for r in g]
        ops = [[int(x) for x in r["thread_ops"].split(";")] for r in g]
        row = dict(zip(keys, key))
        row.update(reps=len(g), mops=f"{st.median(mops):.4f}", q1=f"{q[0]:.4f}", q3=f"{q[2]:.4f}", lo=f"{mops[0]:.4f}", hi=f"{mops[-1]:.4f}",
                   cycles_per_op=f"{med('cycles_per_op'):.1f}", instr_per_op=f"{med('instr_per_op'):.1f}", super_share=f"{med('super_share'):.3f}",
                   sys_share=f"{med('sys_share'):.3f}", csw_per_kop=f"{med('csw_per_kop'):.3f}", contended_share=f"{med('contended_share'):.5f}",
                   lat_p50=f"{med('lat_p50'):.1f}", lat_p95=f"{med('lat_p95'):.1f}", lat_p99=f"{med('lat_p99'):.1f}",
                   lat_p999=f"{med('lat_p999'):.1f}", buckets=g[0]["buckets"], resizes=g[0]["resizes"], stripe_bytes=g[0]["stripe_bytes"],
                   thread_super_min=f"{st.median(min(s) for s in supers):.2f}", thread_super_max=f"{st.median(max(s) for s in supers):.2f}",
                   ops_max_over_min=f"{st.median(max(o) / max(1, min(o)) for o in ops):.2f}")
        out.append(row)
    return out


def speedups(summary, series):
    base = {tuple(r[k] for k in series): float(r["mops"]) for r in summary if r["threads"] == "1"}
    for r in summary:
        r["speedup"] = f"{float(r['mops']) / base[tuple(r[k] for k in series)]:.4f}"


def fit_serial(points):
    """points = [(speedup S, capacity C)]. Amdahl: 1/S = s + (1-s)/C, linear in s."""
    num = sum((1 - 1 / c) * (1 / s - 1 / c) for s, c in points)
    den = sum((1 - 1 / c) ** 2 for s, c in points)
    s = num / den
    err = (sum((1 / (s + (1 - s) / c) - v) ** 2 for v, c in points) / len(points)) ** 0.5
    return s, err


def amdahl(scaling):
    capacity = {(r["n"], r["threads"]): float(r["speedup"]) for r in scaling if r["nolock"] == "1"}
    out = []
    for wl in ("lookup", "mixed", "update"):
        for n in sorted({r["n"] for r in scaling}, key=int):
            for locks in ("1024", "1"):
                pts = sorted((int(r["threads"]), float(r["speedup"]), float(r["mops"])) for r in scaling
                             if r["wl"] == wl and r["n"] == n and r["locks"] == locks and r["nolock"] == "0")
                by_p = [(s, p) for p, s, _ in pts if p > 1]
                by_c = [(s, capacity[(n, str(p))]) for p, s, _ in pts if p > 1]
                small = [(s, capacity[(n, str(p))]) for p, s, _ in pts if 1 < p <= 6]  # all on Super cores
                a, ae = fit_serial(by_p)
                c, ce = fit_serial(by_c)
                b, be = fit_serial(small)
                pred18 = 1 / (b + (1 - b) / capacity[(n, "18")])  # the 1 to 6 thread fit, extrapolated
                out.append(dict(wl=wl, n=n, locks=locks, s_threads=f"{a:.4f}", rms_threads=f"{ae:.3f}", s_capacity=f"{c:.4f}",
                                rms_capacity=f"{ce:.3f}", s_upto6=f"{b:.4f}", rms_upto6=f"{be:.3f}", pred18=f"{pred18:.3f}", speedup6=f"{dict((p, s) for p, s, _ in pts)[6]:.3f}",
                                speedup18=f"{pts[-1][1]:.3f}", capacity6=f"{capacity[(n, '6')]:.3f}", capacity18=f"{capacity[(n, '18')]:.3f}"))
    return out


def main():
    os.makedirs(OUT, exist_ok=True)
    data = {name: load(name) for name in EXPERIMENTS}
    scaling = summarize(data["scaling"], ["wl", "n", "locks", "nolock", "threads"])
    speedups(scaling, ["wl", "n", "locks", "nolock"])
    write("scaling", scaling)
    write("amdahl", amdahl(scaling))
    insert = summarize(data["insert"], ["wl", "n", "locks", "threads"])
    speedups(insert, ["wl", "n", "locks"])
    write("insert", insert)
    write("latency", summarize(data["latency"], ["wl", "n", "locks", "threads"]))
    write("stripes", summarize(data["stripes"], ["exp", "n", "locks", "threads"]))
    fs = summarize(data["fs"], ["spacing", "kind", "threads"])
    for r in fs:  # time per increment as seen by one thread
        r["ns_per_inc"] = f"{int(r['threads']) * 1000 / float(r['mops']):.3f}"
    write("fs", fs)
    write("padding", summarize(data["padding"], ["wl", "locks", "threads", "packed"]))
    write("sizecount", summarize(data["sizecount"], ["wl", "threads", "shared"]))
    for r in data["growth"]:
        r["variant"] = "grow" if r["grow"] == "1" else "fixed"
    write("growth", summarize(data["growth"], ["locks", "threads", "variant", "buckets"]))
    write("alloc", summarize(data["alloc"], ["wl", "n", "locks", "malloc", "threads"]))
    timer = {r["timer_p50"] for r in data["latency"]}
    write("run_info", [dict(raw_rows=INFO["raw_rows"], thermal_rows=INFO["thermal_rows"], timer_p50=";".join(sorted(timer)))])
    print(f"{INFO['raw_rows']} raw rows; all table checks passed; {INFO['thermal_rows']} rows with thermal pressure")


if __name__ == "__main__":
    main()
