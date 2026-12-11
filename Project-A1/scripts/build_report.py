#!/usr/bin/env python3
"""report_src/REPORT.template.md + data/ -> report_src/REPORT.md.

Every measured number in the report comes from here: {{name}} is a value computed
from data/processed or data/raw, {{table:name}} a generated table. The build fails
on an unknown name, on an unused table, or on an en or em dash.
"""
import csv
import glob
import os
import re
import statistics
import sys

import analyze
from paths import OLD_RAW, PROCESSED, RAW, ROOT

KB, MB, GB = 1 << 10, 1 << 20, 1 << 30
V, T = {}, {}


def read(name, folder=PROCESSED):
    with open(os.path.join(folder, name + ".csv")) as f:
        return list(csv.DictReader(f))


def num(x):
    return float(x)


def pick(rows, **where):
    """The single row matching all conditions (numbers compare numerically)."""
    def match(r):
        for k, v in where.items():
            if isinstance(v, str):
                if r[k] != v:
                    return False
            elif r[k] == "" or abs(float(r[k]) - v) > 0.5:
                return False
        return True
    out = [r for r in rows if match(r)]
    if len(out) != 1:
        raise SystemExit(f"expected one row for {where}, got {len(out)}")
    return out[0]


def nearest(rows, size, key="bytes", **where):
    sub = [r for r in rows if all(r[k] == v for k, v in where.items())]
    return min(sub, key=lambda r: abs(num(r[key]) - size))


def size_label(b):
    b = float(b)
    for unit, d in (("GB", GB), ("MB", MB), ("KB", KB)):
        if b >= d:
            x = b / d
            return f"{x:.0f} {unit}" if x >= 10 or abs(x - round(x)) < 0.05 else f"{x:.1f} {unit}"
    return f"{b:.0f} B"


def sig(x, n=3):
    x = float(x)
    if x == 0:
        return "0"
    if abs(x) >= 10 ** n:
        return f"{x:,.0f}"
    s = f"{x:.{n}g}"
    return s


def table(name, caption, header, rows):
    out = [f'<div class="cap tcap">{caption}</div>', "",
           "| " + " | ".join(header) + " |",
           "|" + "|".join("---" for _ in header) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    T[name] = "\n".join(out)


def mechanism1():
    lat = read("chase_random")
    naive = read("chase_naive")
    at = lambda rows, b: nearest(rows, b)
    for key, b in (("4k", 4 * KB), ("128k", 128 * KB), ("512k", 512 * KB), ("2m", 2 * MB), ("8m", 8 * MB),
                   ("16m", 16 * MB), ("32m", 32 * MB), ("128m", 128 * MB), ("1g", GB), ("2g", 2 * GB)):
        r = at(lat, b)
        V[f"lat_{key}"] = sig(r["median"])
        V[f"cyc_{key}"] = sig(r["cycles_per_load"], 2) if num(r["cycles_per_load"]) < 100 else sig(r["cycles_per_load"])
        V[f"naive_{key}"] = sig(at(naive, b)["median"])
    V["naive_ratio_1g"] = f"{num(at(lat, GB)['median']) / num(at(naive, GB)['median']):.1f}"
    V["lat_faulted"] = str(sum(int(r["n_faulted"]) for r in lat + naive))
    table("latency", "Table 3. Random single-cycle pointer chase on a Super core (median of up to 15 repetitions; "
          "cycles from the per-thread counter).",
          ["Working set", "Latency (ns)", "Core cycles", "Sequential chase (ns)", "Reading"],
          [[size_label(at(lat, b)["bytes"]), sig(at(lat, b)["median"]), sig(at(lat, b)["cycles_per_load"]),
            sig(at(naive, b)["median"]), what]
           for b, what in ((32 * KB, "L1D"), (512 * KB, "first L2 step"), (4 * MB, "second L2 step"),
                           (16 * MB, "past L2"), (32 * MB, "ramp, no flat step"), (GB, "DRAM"))])

    tlb = read("chase_tlb")
    med = lambda layout, n: num(pick(tlb, layout=layout, n_nodes=n)["median"])
    rows = []
    for n in (128, 256, 1024, 2048, 4096, 8192, 65536):
        p, r, g = med("packed", n), med("paged_rand", n), med("paged_regular", n)
        rows.append([f"{n:,}", size_label(n * 16 * KB), sig(p), sig(r), sig(g), f"{r - p:.1f}", f"{g - p:.1f}"])
        V[f"tlb_rand_{n}"] = f"{r - p:.1f}"
        V[f"tlb_reg_{n}"] = f"{g - p:.1f}"
    table("tlb", "Table 4. Same number of lines, packed or one per 16 KB page (ns per load).",
          ["Lines (= pages)", "Pages span", "Packed", "Paged, random offset", "Paged, regular offset",
           "Random minus packed", "Regular minus packed"], rows)
    old_tlb = analyze.aggregate(analyze.load("chase_tlb", OLD_RAW), "ns_per_load", ["stride", "n_nodes"])
    old = lambda s: num(pick(old_tlb, stride=float(s), n_nodes=65536.0)["median"])
    V["tlb_old_session"] = f"{old(16512) - old(128):.1f}"

    bw = read("bw")
    g = lambda k, b: num(pick(bw, kernel_cfg=k, bytes=float(b))["median"])
    rows = []
    for b, key in ((32 * KB, "32k"), (512 * KB, "512k"), (8 * MB, "8m"), (64 * MB, "64m"), (GB, "1g")):
        s, r, t = g("read_seq", b), g("read_rand", b), g("triad", b)
        V[f"bw_seq_{key}"], V[f"bw_rand_{key}"], V[f"bw_tri_{key}"] = sig(s), sig(r), sig(t)
        V[f"bw_ratio_{key}"] = f"{s / r:.1f}"
        rows.append([size_label(b), sig(s), sig(r), f"{s / r:.1f}x", sig(t)])
    table("bw", "Table 5. Single-thread bandwidth (GB/s, median).",
          ["Working set", "Read, sequential lines", "Read, random lines", "Seq / random", "Triad"], rows)
    V["bw_l1_bpc"] = sig(pick(bw, kernel_cfg="read_seq", bytes=float(32 * KB))["bytes_per_cycle"])
    V["triad_over_read"] = f"{(g('triad', GB) / g('read_seq', GB) - 1) * 100:.0f}"
    lat1g = num(at(lat, GB)["median"])
    V["inflight_rand"] = f"{g('read_rand', GB) * lat1g / 128:.0f}"
    V["inflight_seq"] = f"{g('read_seq', GB) * lat1g / 128:.0f}"

    oldbw = analyze.aggregate(analyze.load("bw", OLD_RAW), "gbps", ["kernel", "bytes"])
    o = lambda k, b: num(pick(oldbw, kernel=k, bytes=float(b))["median"])
    V["old_bw_l1"] = sig(o("read_seq", 32 * KB))
    V["old_rand_16k"], V["old_rand_16m"] = sig(o("read_rand", 16 * KB)), sig(o("read_rand", 16 * MB))
    V["old_ratio_8m"] = f"{o('read_seq', 8 * MB) / o('read_rand', 8 * MB):.1f}"

    diag = read("chase_diag")
    d = lambda s, design="seq": num(pick(diag, design=design, stride=float(s))["median"])
    strides = (128, 256, 512, 1024, 2048, 4096, 16384, 65536)
    for x in strides:
        V[f"diag_{x}"], V[f"diag_rand_{x}"] = sig(d(x)), sig(d(x, "random"))
    for x in (128, 256, 512):
        V[f"diag_rate_{x}"] = f"{x / d(x):.1f}"
    ratios = {x: d(x, "random") / d(x) for x in strides}
    V["diag_ratio_min"], V["diag_ratio_max"] = f"{min(ratios.values()):.1f}", f"{max(ratios.values()):.0f}"
    V["h9a_min"] = f"{min(ratios[x] for x in (128, 256, 512, 1024)):.1f}"
    V["h9b_16k"], V["h9b_64k"] = f"{ratios[16384]:.1f}", f"{ratios[65536]:.1f}"
    table("stride", "Table 11. Both visiting orders over the same nodes in a 1 GB buffer, by node spacing "
          "(median ns per load).",
          ["Node spacing"] + [size_label(x) for x in strides],
          [["Lines touched"] + [size_label(GB // x * 128) for x in strides],
           ["Sequential order"] + [sig(d(x)) for x in strides],
           ["Random order"] + [sig(d(x, "random")) for x in strides],
           ["Random / sequential"] + [f"{ratios[x]:.1f}x" for x in strides]])


def mechanism2():
    thr = read("qos_throughput_munits_s")
    share = read("qos_cpu_over_wall")
    p99 = read("qos_p99_chunk_us")
    place = read("qos_placement_means")

    def get(rows, kind, qos="default", policy="plain", threads=1, hog=0, where="inside", col="median"):
        return num(pick(rows, kind=kind, qos_req=qos, policy=policy, threads=float(threads), hog=float(hog),
                        qos_where=where)[col])

    idle = [("Thread QoS interactive", "interactive", "plain"), ("Thread QoS default", "default", "plain"),
            ("Thread QoS background", "background", "plain"), ("taskpolicy -c utility", "none", "clamp_utility"),
            ("taskpolicy -c background", "none", "clamp_background"), ("taskpolicy -b", "none", "bg_b")]
    rows = []
    for label, q, p in idle:
        rows.append([label, sig(get(thr, "compute", q, p), 4), sig(get(thr, "mem", q, p)),
                     f"{get(thr, 'compute', q, p, col='super_share'):.2f}",
                     f"{get(thr, 'compute', q, p, col='ghz'):.2f}",
                     f"{get(thr, 'compute', q, p, col='cycles_per_unit'):.2f}"])
    table("idle", "Table 6. One thread, idle machine (medians of 15 repetitions). Share, clock and cycles are for "
          "the compute loop.",
          ["Setting", "Compute (M multiply-adds/s)", "DRAM chase (M loads/s)", "Share of cycles on Super",
           "Clock (GHz)", "Cycles per multiply-add"], rows)
    plain = get(thr, "compute")
    V["compute_plain"] = sig(plain, 4)
    V["compute_bg_b"] = sig(get(thr, "compute", "none", "bg_b"))
    V["slow_compute_b"] = f"{plain / get(thr, 'compute', 'none', 'bg_b'):.2f}"
    V["slow_compute_c"] = f"{plain / get(thr, 'compute', 'none', 'clamp_background'):.2f}"
    V["slow_mem_b"] = f"{get(thr, 'mem') / get(thr, 'mem', 'none', 'bg_b'):.2f}"
    V["slow_mem_c"] = f"{get(thr, 'mem') / get(thr, 'mem', 'none', 'clamp_background'):.2f}"
    ghz_p, ghz_b = get(thr, "compute", col="ghz"), get(thr, "compute", "none", "bg_b", col="ghz")
    V["ghz_plain"], V["ghz_bg"], V["clock_ratio"] = f"{ghz_p:.2f}", f"{ghz_b:.2f}", f"{ghz_p / ghz_b:.2f}"
    V["cpu_plain"] = f"{get(thr, 'compute', col='cycles_per_unit'):.2f}"
    V["cpu_bg"] = f"{get(thr, 'compute', 'none', 'bg_b', col='cycles_per_unit'):.2f}"
    worst = 0.0
    for kind in ("compute", "mem"):
        for p in ("clamp_background", "bg_b"):
            r = pick(thr, kind=kind, qos_req="none", policy=p, threads=1.0, hog=0.0)
            worst = max(worst, (num(r["q3"]) - num(r["q1"])) / num(r["median"]))
    V["bg_iqr_max"] = f"{worst * 100:.0f}"
    classes = [get(thr, "compute", q) for q in ("interactive", "initiated", "default", "utility", "background")]
    V["qos_spread"] = f"{(max(classes) / min(classes) - 1) * 100:.1f}"

    rows = []
    for n in (1, 4, 6, 12, 18, 36):
        row = [str(n)]
        for q in ("default", "background"):
            s = get(share, "compute", q, threads=n)
            pm = pick(place, kind="compute", qos_req=q, policy="plain", threads=float(n), hog=0.0, qos_where="inside")
            row += [sig(get(thr, "compute", q, threads=n), 4), f"{s * n:.1f}",
                    f"{num(pm['super_share_mean']):.2f}", f"{num(pm['ghz_mean']):.2f}",
                    f"{get(p99, 'compute', q, threads=n) / 1000:.1f}"]
            V[f"thr_{q}_{n}"] = sig(get(thr, "compute", q, threads=n), 4)
            V[f"busy_{q}_{n}"] = f"{s * n:.1f}"
            V[f"share_{q}_{n}"] = f"{num(pm['super_share_mean']):.2f}"
            V[f"ghz_{q}_{n}"] = f"{num(pm['ghz_mean']):.2f}"
            V[f"cow_{q}_{n}"] = f"{s:.2f}"
        rows.append(row)
    table("threads", "Table 7. Compute loop with N threads at thread QoS default (D) or background (B). "
          "Per-thread throughput in M/s; busy = N times CPU time over wall time; p99 in ms. Throughput, busy and "
          "p99 are medians; Super share and clock are means because some background runs are bimodal.",
          ["N", "D M/s", "D busy cores", "D Super share", "D GHz", "D p99",
           "B M/s", "B busy cores", "B Super share", "B GHz", "B p99"], rows)
    for n in (4, 6, 12, 18):
        V[f"drop_{n}"] = f"{(1 - get(thr, 'compute', threads=n) / plain) * 100:.1f}"
    V["p99_ratio_36"] = f"{get(p99, 'compute', threads=36) / get(p99, 'compute'):.0f}"
    bg_busy = [get(share, "compute", "background", threads=n) * n for n in (6, 12, 18, 36)]
    V["busy_bg_min"], V["busy_bg_max"] = f"{min(bg_busy):.1f}", f"{max(bg_busy):.1f}"
    V["mem_bg4_cyc"] = sig(get(thr, "mem", "background", threads=4, col="cycles_per_unit"))
    V["mem_bg4_ghz"] = f"{get(thr, 'mem', 'background', threads=4, col='ghz'):.2f}"
    V["mem_bg4_ns"] = f"{1000 / get(thr, 'mem', 'background', threads=4):.0f}"
    V["mem_bg1_ns"] = f"{1000 / get(thr, 'mem', 'none', 'clamp_background'):.0f}"
    for n in (18, 36):
        V[f"mem_instr_{n}"] = sig(get(thr, "mem", threads=n, col="instr_per_unit"), 3)
    qraw = [num(r["instr_per_unit"]) for r in analyze.load("qos")
            if r["kind"] == "mem" and r["threads"] == "36" and r["qos_req"] == "default" and r["hog"] == "0"]
    V["mem_instr_36_lo"], V["mem_instr_36_hi"] = f"{min(qraw):.0f}", f"{max(qraw):,.0f}"

    hog = [("Thread QoS interactive", "interactive", "plain", "inside"),
           ("Thread QoS default", "default", "plain", "inside"),
           ("Thread QoS utility", "utility", "plain", "inside"),
           ("Thread QoS background", "background", "plain", "inside"),
           ("Control: QoS background set on main thread only", "background", "plain", "main_after"),
           ("taskpolicy -c background", "none", "clamp_background", "inside"),
           ("taskpolicy -b", "none", "bg_b", "inside")]
    rows = []
    for label, q, p, w in hog:
        cells = [label]
        for kind in ("compute", "mem"):
            cells += [f"{get(share, kind, q, p, hog=1, where=w):.3f}", sig(get(thr, kind, q, p, hog=1, where=w)),
                      f"{get(p99, kind, q, p, hog=1, where=w) / 1000:.0f}"]
        rows.append(cells)
    table("hog", "Table 8. One worker against a 36-thread user-interactive hog in another process. CPU = CPU time "
          "over wall time; rate in M units/s; p99 chunk time in ms. The two taskpolicy rows use 10 or 20 chunks "
          "instead of 200, so their p99 is effectively the maximum.",
          ["Worker setting", "Compute CPU", "Compute rate", "Compute p99", "DRAM CPU", "DRAM rate", "DRAM p99"], rows)
    tq = [get(share, k, q, hog=1) for k in ("compute", "mem")
          for q in ("interactive", "initiated", "default", "utility", "background")]
    V["hog_share_min"], V["hog_share_max"] = f"{min(tq):.2f}", f"{max(tq):.2f}"
    V["hog_share_diff"] = f"{abs(get(share, 'compute', 'default', hog=1) - get(share, 'compute', 'background', hog=1)):.3f}"
    V["hog_b_share"] = f"{get(share, 'compute', 'none', 'bg_b', hog=1) * 100:.2f}"
    V["hog_b_ghz"] = f"{get(thr, 'compute', 'none', 'bg_b', hog=1, col='ghz'):.2f}"
    V["hog_b_p99"] = f"{get(p99, 'compute', 'none', 'bg_b', hog=1) / 1000:.0f}"
    V["hog_b_p99x"] = f"{get(p99, 'compute', 'none', 'bg_b', hog=1) / get(p99, 'compute'):.0f}"
    V["hog_b_rate"] = sig(get(thr, "compute", "none", "bg_b", hog=1))

    V["hog_b_slow_compute"] = f"{get(thr, 'compute', hog=1) / get(thr, 'compute', 'none', 'bg_b', hog=1):.0f}"
    V["hog_b_slow_mem"] = f"{get(thr, 'mem', hog=1) / get(thr, 'mem', 'none', 'bg_b', hog=1):.0f}"

    probes = []
    for path in sorted(glob.glob(os.path.join(RAW, "coretype_*.csv"))):
        with open(path) as f:
            probes += list(csv.DictReader(f))
    key = lambda w, q, n: [r for r in probes if r["wrap"] == w and r["qos"] == q and r["threads"] == n][-1]
    def span(w, q, n):
        v = sorted(float(r["super_share"]) for r in probes if r["wrap"] == w and r["qos"] == q and r["threads"] == n)
        return f"{v[0]:.3f}" if v[0] == v[-1] else f"{v[0]:.3f} to {v[-1]:.3f}"

    V["xc_default"] = span("none", "default", "1")
    V["xc_bg1"] = span("none", "background", "1")
    V["xc_taskpolicy"] = key("/usr/sbin/taskpolicy -b", "none", "1")["super_share"]
    V["xc_bg4"] = key("none", "background", "4")["super_share"]

    with open(sorted(glob.glob(os.path.join(ROOT, "data", "diagnostics", "mempressure_*.csv")))[-1]) as f:
        pm = list(csv.DictReader(f))
    rows = []
    for threads, mb in (("18", "64"), ("18", "256"), ("36", "64"), ("36", "256")):
        sub = [r for r in pm if r["threads"] == threads and r["mb_per_thread"] == mb]
        m = lambda c: statistics.median(num(r[c]) for r in sub)
        V[f"mp_instr_{threads}_{mb}"] = sig(m("instr_per_load"), 3)
        V[f"mp_rate_{threads}_{mb}"] = sig(m("munits_s_per_thread"))
        V[f"mp_decomp_{threads}_{mb}"] = f"{m('decompressions') / 1e6:.2f}"
        rows.append([threads, f"{mb}&nbsp;MB", f"{int(threads) * int(mb) / 1024:.1f}&nbsp;GB", sig(m("instr_per_load")),
                     sig(m("munits_s_per_thread")), f"{m('decompressions') / 1e6:.2f}"])
    inv = [num(r["instr_per_load"]) for r in pm if r["threads"] == "36" and r["mb_per_thread"] == "256"]
    V["mp_instr_lo"], V["mp_instr_hi"] = f"{min(inv):,.0f}", f"{max(inv):,.0f}"
    table("pressure", "Table 12. Follow-up diagnostic for the 36-thread memory runs (medians of 3 invocations).",
          ["Threads", "Buffer per thread", "Total", "Instructions per load", "Rate per thread (M loads/s)",
           "System page decompressions per invocation (millions)"], rows)
    V["swap_used_gb"] = f"{max(num(r['swap_used_mb_before']) for r in pm) / 1024:.0f}"


def interaction():
    lat = read("inter_latency")
    by = lambda c, b: pick(lat, cond=c, bytes=float(b))
    sizes = sorted({int(float(r["bytes"])) for r in lat})
    ns = lambda c, b: num(by(c, b)["median"])
    cyc = lambda c, b: num(by(c, b)["cycles_per_load"])
    close = lambda t: min(sizes, key=lambda s: abs(s - t))
    rows = []
    for t, key in ((32 * KB, "32k"), (128 * KB, "128k"), (512 * KB, "512k"), (4 * MB, "4m"), (8 * MB, "8m"),
                   (12 * MB, "12m"), (32 * MB, "32m"), (GB, "1g")):
        b = close(t)
        for c in "SHB":
            V[f"i_{c}_{key}"] = sig(ns(c, b))
            V[f"ic_{c}_{key}"] = sig(cyc(c, b))
        V[f"i_HS_{key}"] = f"{ns('H', b) / ns('S', b):.2f}"
        V[f"i_BS_{key}"] = f"{ns('B', b) / ns('S', b):.1f}"
        rows.append([size_label(b), sig(ns("S", b)), sig(ns("H", b)), sig(ns("B", b)),
                     f"{ns('H', b) / ns('S', b):.2f}x", f"{ns('B', b) / ns('S', b):.1f}x",
                     f"{cyc('H', b) / cyc('S', b):.2f}x", f"{cyc('B', b) / cyc('S', b):.2f}x"])
    table("inter", "Table 9. Latency by placement (ns per load) and ratios to the Super core.",
          ["Working set", "S ns", "H ns", "B ns", "H/S time", "B/S time", "H/S cycles", "B/S cycles"], rows)
    for c in "HB":
        ratios = [(ns(c, b) / ns("S", b), b) for b in sizes]
        lo, hi = min(ratios), max(ratios)
        V[f"{c}S_min"], V[f"{c}S_min_at"] = f"{lo[0]:.2f}", size_label(lo[1])
        V[f"{c}S_max"], V[f"{c}S_max_at"] = f"{hi[0]:.1f}", size_label(hi[1])
    inside = [b for b in sizes if b <= 32 * KB]
    V["h7a_cyc_dev"] = f"{max(abs(cyc(c, b) / cyc('S', b) - 1) for c in 'HB' for b in inside) * 100:.1f}"
    V["h7a_HS"] = f"{max(ns('H', b) / ns('S', b) for b in inside):.2f}"
    V["h7a_BS"] = f"{statistics.median(ns('B', b) / ns('S', b) for b in inside):.2f}"
    clk = statistics.median(num(by("S", b)["ghz"]) / num(by("B", b)["ghz"]) for b in inside)
    V["h7a_clock"] = f"{clk:.2f}"
    big = [b for b in sizes if b >= 256 * MB]
    V["h7c_HS"] = f"{max(ns('H', b) / ns('S', b) for b in big):.2f}"
    V["h7c_BS_min"] = f"{min(ns('B', b) / ns('S', b) for b in big):.2f}"
    V["h7c_BS_max"] = f"{max(ns('B', b) / ns('S', b) for b in big):.2f}"
    for c in "SHB":
        V[f"ghz_{c}"] = f"{statistics.median(num(by(c, b)['ghz']) for b in sizes):.2f}"
    V["u_dev"] = f"{statistics.median(abs(ns('U', b) / ns('S', b) - 1) for b in sizes) * 100:.1f}"
    V["offtier"] = str(sum(int(r["n_offtier"]) for r in lat))
    V["lat_reps_min"] = str(min(int(r["n"]) for r in lat))

    bw = read("inter_bw")
    rows = []
    for k, klab in (("read_seq", "Sequential"), ("read_rand", "Random")):
        for t, key in ((32 * KB, "l1"), (8 * MB, "8m"), (GB, "1g")):
            g = {c: num(pick(bw, cond=c, kernel_cfg=k, bytes=float(t))["median"]) for c in "SHB"}
            rows.append([f"{klab}, {size_label(t)}", sig(g["S"]), sig(g["H"]), sig(g["B"]),
                         f"{g['H'] / g['S']:.2f}x", f"{g['B'] / g['S']:.2f}x"])
            V[f"ib_{k}_{key}_HS"] = f"{g['H'] / g['S']:.2f}"
            V[f"ib_{k}_{key}_BS"] = f"{g['B'] / g['S']:.2f}"
    table("interbw", "Table 10. Single-thread read bandwidth by placement (GB/s).",
          ["Line order, working set", "S", "H", "B", "H/S", "B/S"], rows)

    t18 = read("inter_18t_ns")
    for key, b in (("32k", 32 * KB), ("128k", 128 * KB), ("512k", 512 * KB)):
        for tier in ("Super", "Performance"):
            V[f"t18_{tier}_{key}"] = sig(nearest(t18, b, tier=tier)["median"])
    r = nearest(t18, 12 * MB, tier="mixed")
    V["t18_12m"], V["t18_12m_share"] = sig(r["median"]), f"{num(r['super_share']):.2f}"


def checks():
    log = open(os.path.join(ROOT, "data", "diagnostics", "test_harness.log")).read()
    if "all tests passed" not in log:
        raise SystemExit("test log does not show a pass")
    V["tests_ok"] = str(len(re.findall(r"^ok:", log, re.M)))
    m = re.search(r"add chain: ([\d.]+) cycles/add", log)
    V["add_cycles"] = m.group(1)
    m = re.search(r"chase: ([\d.]+) instructions/step, ([\d.]+) cycles/step", log)
    V["chase_instr"], V["chase_cycles"] = m.group(1), m.group(2)
    noise = {r["metric"]: r for r in read("noise_summary")}
    V["timer_res"] = sig(noise["timer_granularity"]["median"])
    V["timer_over"] = sig(noise["timer_overhead"]["median"], 2)
    V["noise_iqr"] = f"{num(noise['fixed_work_summary_iqr_over_median']['median']) * 100:.1f}"
    throttled = total = 0
    for path in glob.glob(os.path.join(RAW, "*.csv")):
        with open(path) as f:
            rows = list(csv.DictReader(f))
        if rows and "throttled" in rows[0]:
            total += len(rows)
            throttled += sum(r["throttled"] == "1" for r in rows)
    V["rows_total"], V["rows_throttled"] = f"{total:,}", str(throttled)
    rep = read("replication")
    table("replication", "Table 14. Headline values of the 6 October session (macOS 26.5.2) repeated on 11 December "
          "(macOS 27.0.1).",
          ["Metric", "6 October", "11 December", "Difference"],
          [[r["metric"], r["oct06_macos26.5.2"], r["current"], f"{r['difference_pct']}%"] for r in rep])
    V["rep_max"] = f"{max(abs(num(r['difference_pct'])) for r in rep):.1f}"


def main():
    mechanism1()
    mechanism2()
    interaction()
    checks()
    src = open(os.path.join(ROOT, "report_src", "REPORT.template.md"), encoding="utf-8").read()
    used = set()

    def sub(m):
        name = m.group(1)
        if name.startswith("table:"):
            used.add(name[6:])
            return T[name[6:]]
        if name not in V:
            raise SystemExit(f"template uses unknown value {name}")
        return V[name]

    out = re.sub(r"\{\{([^}]+)\}\}", sub, src)
    if set(T) - used:
        raise SystemExit(f"tables never used: {sorted(set(T) - used)}")
    bad = [i + 1 for i, line in enumerate(out.splitlines()) if "—" in line or "–" in line]
    if bad:
        raise SystemExit(f"en or em dash on lines {bad}")
    open(os.path.join(ROOT, "report_src", "REPORT.md"), "w", encoding="utf-8").write(out)
    print(f"wrote report_src/REPORT.md ({len(V)} values, {len(T)} tables)")


if __name__ == "__main__":
    sys.exit(main())
