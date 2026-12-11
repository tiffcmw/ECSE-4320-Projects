#!/usr/bin/env python3
"""report_src/REPORT.template.md + data/processed -> report_src/REPORT.md.

Measured numbers in the report come from here: {{name}} is a value computed from the saved data,
{{table:name}} a generated table. The build fails on an unknown name, an unused table, or an en or
em dash. (Same scheme as Projects A1 to A3.)"""
import csv
import glob
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROC = os.path.join(ROOT, "data", "processed")
SIZES = {"16384": "2^14", "131072": "2^17", "1048576": "2^20"}
TAG = {"16384": "s", "131072": "m", "1048576": "l"}
WL = ["lookup", "mixed", "update", "insert"]
V, T = {}, {}


def read(name):
    return list(csv.DictReader(open(os.path.join(PROC, name + ".csv"))))


S, I, A, L, ST, FS, P, SC, G, AL = [read(n) for n in
                                     ("scaling", "insert", "amdahl", "latency", "stripes", "fs", "padding", "sizecount", "growth", "alloc")]


def one(rows, **kw):
    out = [r for r in rows if all(r[k] == str(v) for k, v in kw.items())]
    if len(out) != 1:
        raise SystemExit(f"{kw}: {len(out)} matches")
    return out[0]


def f(x):
    x = float(x)
    if x >= 100:
        return f"{x:,.0f}"
    if x >= 10:
        return f"{x:.1f}"
    return f"{x:.2f}" if x >= 1 else f"{x:.3g}"


def us(ns):
    ns = float(ns)
    return f"{ns / 1000:.1f} us" if ns >= 1000 else f"{ns:.0f} ns"


def pct(x, d=0):
    return f"{100 * float(x):.{d}f}%"


def table(name, caption, header, rows):
    md = [f'<div class="cap tcap">{caption}</div>', "", "| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    md += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    T[name] = "\n".join(md)


def row(wl, n, locks, threads, nolock=0):
    if wl == "insert":
        return one(I, n=n, locks=locks, threads=threads)
    return one(S, wl=wl, n=n, locks=locks, threads=threads, nolock=nolock)


def mops(wl, n, locks, threads, nolock=0):
    return float(row(wl, n, locks, threads, nolock)["mops"])


def scaling():
    rows = []
    for wl in WL:
        for n in SIZES:
            cells = [wl, SIZES[n]]
            for locks in (1, 1024):
                cells += [f(mops(wl, n, locks, t)) for t in (1, 6, 18)]
            cells.append(" / ".join(f(mops(wl, n, 1024, t, 1)) for t in (1, 6, 18)) if wl == "lookup" else "")
            rows.append(cells)
            for t in (1, 2, 6, 8, 18):
                for locks, tag in ((1, "g"), (1024, "x")):
                    V[f"{tag}_{wl}_{TAG[n]}_{t}"] = f(mops(wl, n, locks, t))
    table("scaling", "Table 3. Throughput in million operations/s (median of 5). N is the number of keys.",
          ["Workload", "N", "Global 1t", "6t", "18t", "Striped 1t", "6t", "18t", "No lock 1 / 6 / 18t"], rows)
    V["g_worst"] = f"{max(mops(w, n, 1, 18) / mops(w, n, 1, 1) for w in WL for n in SIZES):.2f}"
    V["g_best"] = f"{min(mops(w, n, 1, 18) / mops(w, n, 1, 1) for w in WL for n in SIZES):.2f}"
    V["one_thread_gap"] = pct(max(abs(mops(w, n, 1024, 1) / mops(w, n, 1, 1) - 1) for w in WL for n in SIZES))
    ratio = [mops(w, n, 1024, 18) / mops(w, n, 1, 18) for w in WL for n in SIZES]
    V["ratio18_lo"], V["ratio18_hi"] = f"{min(ratio):.1f}", f"{max(ratio):.1f}"
    for n in SIZES:
        t = TAG[n]
        V[f"cap6_{t}"] = pct(mops("lookup", n, 1024, 6) / mops("lookup", n, 1024, 6, 1))
        V[f"cap18_{t}"] = pct(mops("lookup", n, 1024, 18) / mops("lookup", n, 1024, 18, 1))
        V[f"nolock_gain_{t}"] = f"{mops('lookup', n, 1024, 18, 1) / mops('lookup', n, 1024, 6, 1):.1f}"
        for t_ in (8,):
            V[f"nl_{t}_{t_}"] = f(mops("lookup", n, 1024, t_, 1))
        V[f"nl_{t}_6"] = f(mops("lookup", n, 1024, 6, 1))
    for wl in ("lookup", "mixed", "update"):
        for n in SIZES:
            V[f"sp18_{wl}_{TAG[n]}"] = f"{float(row(wl, n, 1024, 18)['speedup']):.2f}"
            V[f"sp6_{wl}_{TAG[n]}"] = f"{float(row(wl, n, 1024, 6)['speedup']):.2f}"
    drop = [mops(w, n, 1024, 8) / mops(w, n, 1024, 6) for w in ("lookup", "mixed", "update") for n in SIZES]
    V["drop_lo"], V["drop_hi"] = pct(1 - max(drop)), pct(1 - min(drop))
    V["ins_best_s"] = f(max(mops("insert", "16384", 1024, t) for t in (2, 4, 6, 8, 12, 16, 18)))
    V["ins_best_m"] = f(max(mops("insert", "131072", 1024, t) for t in (2, 4, 6, 8, 12, 16, 18)))
    V["ins_best_l"] = f(max(mops("insert", "1048576", 1024, t) for t in (2, 4, 6, 8, 12, 16, 18)))
    iqr = [(float(r["q3"]) - float(r["q1"])) / float(r["mops"]) for r in S + I]
    V["iqr_med"], V["iqr_max"] = pct(sorted(iqr)[len(iqr) // 2], 1), pct(max(iqr))

    rows = []
    for t in (1, 2, 6, 8, 18):
        g, x = row("mixed", "16384", 1, t), row("mixed", "16384", 1024, t)
        rows.append([t, pct(x["super_share"]), f"{pct(x['thread_super_min'])} to {pct(x['thread_super_max'])}",
                     *[c for r in (g, x) for c in (f(r["cycles_per_op"]), f(r["instr_per_op"]), pct(r["sys_share"]), f(r["csw_per_kop"]))]])
        for r, tag in ((g, "g"), (x, "x")):
            V[f"cyc_{tag}_{t}"], V[f"ins_{tag}_{t}"] = f(r["cycles_per_op"]), f(r["instr_per_op"])
            V[f"sys_{tag}_{t}"], V[f"csw_{tag}_{t}"] = pct(r["sys_share"]), f(r["csw_per_kop"])
        V[f"super_{t}"] = pct(x["super_share"])
    V["thread_super_lo"], V["thread_super_hi"] = pct(row("mixed", "16384", 1024, 18)["thread_super_min"]), pct(row("mixed", "16384", 1024, 18)["thread_super_max"])
    table("counters", "Table 4. Mixed workload, N = 2^14. Super: share of all thread cycles on Super cores (per thread: lowest to highest). "
          "Cycles and instructions per operation (including kernel), share of CPU time in the kernel, context switches per 1,000 operations.",
          ["Threads", "Super (striped)", "Per thread", "Global: cyc", "instr", "kernel", "csw", "Striped: cyc", "instr", "kernel", "csw"], rows)


def stripes():
    rows = []
    for locks in (1, 4, 16, 64, 256, 1024, 4096):
        cells = [f"{locks:,}"]
        for n in ("16384", "1048576"):
            for t in (6, 18):
                a, c = one(ST, exp="tput", n=n, locks=locks, threads=t), one(ST, exp="contend", n=n, locks=locks, threads=t)
                cells.append(f"{f(a['mops'])} ({pct(c['contended_share'], 2)})")
                V[f"st_{TAG[n]}_{locks}_{t}"] = f(a["mops"])
                V[f"con_{TAG[n]}_{locks}_{t}"] = pct(c["contended_share"], 2)
                V[f"stsys_{TAG[n]}_{locks}_{t}"] = pct(a["sys_share"])
        rows.append(cells)
    table("stripes", "Table 5. Mixed workload against stripe count: million operations/s, and in brackets the share of lock acquisitions "
          "that found the lock held (from separate instrumented runs).",
          ["Stripes", "2^14, 6t", "2^14, 18t", "2^20, 6t", "2^20, 18t"], rows)
    gain = [float(one(ST, exp="tput", n=n, locks=4096, threads=t)["mops"]) / float(one(ST, exp="tput", n=n, locks=1024, threads=t)["mops"]) - 1
            for n in ("16384", "1048576") for t in (6, 18)]
    V["st_gain_lo"], V["st_gain_hi"] = pct(min(gain)), pct(max(gain))


def amdahl():
    rows = []
    for wl in ("lookup", "mixed", "update"):
        for n in SIZES:
            a, g = one(A, wl=wl, n=n, locks=1024), one(A, wl=wl, n=n, locks=1)
            rows.append([wl, SIZES[n], f"{float(a['s_upto6']):.3f}", f"{float(a['speedup18']):.2f}", f"{float(a['pred18']):.2f}",
                         f"{float(a['s_capacity']):.3f} ({float(a['rms_capacity']):.2f})", f"{float(a['s_threads']):.3f}",
                         f"{float(g['s_capacity']):.1f}"])
            for k in ("s_upto6", "s_capacity", "s_threads"):
                V[f"{k}_{wl}_{TAG[n]}"] = f"{float(a[k]):.3f}"
            V[f"pred_{wl}_{TAG[n]}"] = f"{float(a['pred18']):.2f}"
    table("amdahl", "Table 6. Amdahl fits, 1/S = s + (1 - s)/C. C is the no-lock lookup speedup at the same thread count and N "
          "(the capacity curve); for mixed and update it is an approximation. RMS error of S in brackets.",
          ["Striped workload", "N", "s, fit to 1 to 6t", "S(18) measured", "S(18) predicted by that fit", "s, all points (RMS)",
           "s against thread count", "Global mutex s"], rows)
    over = [float(a["pred18"]) / float(a["speedup18"]) - 1 for a in A if a["locks"] == "1024"]
    V["over_lo"], V["over_hi"] = pct(min(over)), pct(max(over))
    gs = [float(a["s_capacity"]) for a in A if a["locks"] == "1"]
    V["gs_lo"], V["gs_hi"] = f"{min(gs):.1f}", f"{max(gs):.1f}"
    cap18 = [float(a["capacity18"]) for a in A]
    V["c18_lo"], V["c18_hi"] = f"{min(cap18):.1f}", f"{max(cap18):.1f}"


def latency():
    rows = []
    for wl in ("lookup", "mixed", "update"):
        for n in SIZES:
            for t in (6, 18):
                g, x = one(L, wl=wl, n=n, locks=1, threads=t), one(L, wl=wl, n=n, locks=1024, threads=t)
                rows.append([wl, SIZES[n], t] + [us(r[q]) for r in (g, x) for q in ("lat_p50", "lat_p95", "lat_p99", "lat_p999")])
    table("latency", "Table 7. Latency of single operations (every 8th timed; median over 3 runs of each percentile). The clock ticks every 41.7 ns.",
          ["Workload", "N", "t", "Global p50", "p95", "p99", "p99.9", "Striped p50", "p95", "p99", "p99.9"], rows)
    for n in SIZES:
        g, x = one(L, wl="mixed", n=n, locks=1, threads=18), one(L, wl="mixed", n=n, locks=1024, threads=18)
        for r, tag in ((g, "g"), (x, "x")):
            for q in ("lat_p50", "lat_p99", "lat_p999"):
                V[f"{q}_{tag}_{TAG[n]}"] = us(r[q])
        V[f"p99_ratio_{TAG[n]}"] = f"{float(g['lat_p99']) / float(x['lat_p99']):.0f}"


def false_sharing():
    rows = []
    for spacing in (8, 32, 64, 128, 256):
        cells = [spacing]
        for kind in ("rmw", "plain"):
            for t in (1, 2, 6, 18):
                r = one(FS, spacing=spacing, kind=kind, threads=t)
                cells.append(f"{float(r['ns_per_inc']):.2f}")
                V[f"fs_{kind}_{spacing}_{t}"] = f"{float(r['ns_per_inc']):.2f}"
        rows.append(cells)
        V[f"fs_rmw_{spacing}_12"] = f"{float(one(FS, spacing=spacing, kind='rmw', threads=12)['ns_per_inc']):.2f}"
    table("fs", "Table 8. Per-thread counters: ns per increment, by distance between counters and thread count.",
          ["Bytes apart", "fetch-add 1t", "2t", "6t", "18t", "load+store 1t", "2t", "6t", "18t"], rows)
    ratio = lambda s, t, k="rmw": float(one(FS, spacing=s, kind=k, threads=t)["ns_per_inc"]) / float(one(FS, spacing=128, kind=k, threads=t)["ns_per_inc"])
    V["fs8_lo"], V["fs8_hi"] = f"{min(ratio(8, t) for t in (2, 4, 6, 12, 18)):.1f}", f"{max(ratio(8, t) for t in (2, 4, 6, 12, 18)):.0f}"
    V["fs64_small"] = pct(max(abs(ratio(64, t) - 1) for t in (2, 4, 6)))
    V["fs64_12"], V["fs64_18"] = f"{ratio(64, 12):.1f}", f"{ratio(64, 18):.1f}"
    V["fs_plain_8_18"] = f"{ratio(8, 18, 'plain'):.2f}"
    V["fs256_dev"] = pct(max(abs(ratio(256, t) - 1) for t in (2, 4, 6, 12, 18)), 1)

    rows = []
    for wl in ("lookup", "mixed"):
        for locks in (16, 1024):
            for t in (6, 18):
                a, b = one(P, wl=wl, locks=locks, threads=t, packed=0), one(P, wl=wl, locks=locks, threads=t, packed=1)
                d = float(b["mops"]) / float(a["mops"]) - 1
                rows.append([wl, locks, t, f(a["mops"]), f(b["mops"]), pct(d)])
                V[f"pad_{wl}_{locks}_{t}"] = pct(-d)
    table("padding", "Table 9. Stripe locks one per 128 B line against packed (72 B apart). N = 2^14, million operations/s, median of 9.",
          ["Workload", "Stripes", "Threads", "Padded", "Packed", "Change"], rows)
    V["pad_stride"] = one(P, wl="lookup", locks=16, threads=6, packed=1)["stripe_bytes"]

    rows = []
    for wl in ("update", "mixed"):
        for t in (1, 6, 18):
            a, b = one(SC, wl=wl, threads=t, shared=0), one(SC, wl=wl, threads=t, shared=1)
            d = float(b["mops"]) / float(a["mops"]) - 1
            rows.append([wl, t, f(a["mops"]), f(b["mops"]), pct(d)])
            V[f"sc_{wl}_{t}"] = pct(-d)
    table("sizecount", "Table 10. A count per stripe against one shared atomic size counter. 1024 stripes, N = 2^14, median of 9.",
          ["Workload", "Threads", "Count per stripe", "Shared counter", "Change"], rows)


def bugs_alloc_growth():
    rows = list(csv.DictReader(open(os.path.join(ROOT, "data", "raw", "bugs.csv"))))
    out = []
    for bug, label in (("stale_bucket", "Bucket chosen before the lock is taken"), ("size_race", "Shared size updated outside any lock")):
        plain = [r for r in rows if r["bug"] == bug and r["build"] == "plain"]
        count = {o: sum(r["outcome"] == o for r in plain) for o in ("crashed", "failed checks", "passed", "hung")}
        tsan = one(rows, bug=bug, build="tsan")["outcome"]
        out.append([label, tsan, len(plain), count["crashed"], count["failed checks"], count["passed"] + count["hung"]])
        V[f"bug_{bug}_crash"], V[f"bug_{bug}_fail"], V["bug_runs"] = str(count["crashed"]), str(count["failed checks"]), str(len(plain))
        V[f"bug_{bug}_caught"] = str(count["crashed"] + count["failed checks"])
    table("bugs", "Table 11. Injected bugs (compile-time variants): ThreadSanitizer, and 20 runs of the stress test without it.",
          ["Bug", "ThreadSanitizer", "Plain runs", "Crashed", "Failed checks", "Passed or hung"], out)

    rows = []
    for wl in ("update", "mixed"):
        for n in ("16384", "1048576"):
            for locks in (1024, 1):
                cells = [wl, SIZES[n], "striped" if locks > 1 else "global"]
                for t in (1, 2, 4, 6, 18):
                    c, m = one(AL, wl=wl, n=n, locks=locks, threads=t, malloc=0), one(AL, wl=wl, n=n, locks=locks, threads=t, malloc=1)
                    cells.append(f"{f(c['mops'])} / {f(m['mops'])}")
                    if locks > 1:
                        V[f"al_{wl}_{TAG[n]}_{t}_c"], V[f"al_{wl}_{TAG[n]}_{t}_m"] = f(c["mops"]), f(m["mops"])
                        V[f"al_{wl}_{TAG[n]}_{t}_gain"] = pct(float(c["mops"]) / float(m["mops"]) - 1)
                rows.append(cells)
    table("alloc", "Table 12. Node cache / malloc, million operations/s.", ["Workload", "N", "Locks", "1t", "2t", "4t", "6t", "18t"], rows)
    V["al_instr_c"] = f(one(AL, wl="update", n="16384", locks=1024, threads=2, malloc=0)["instr_per_op"])
    V["al_instr_m"] = f(one(AL, wl="update", n="16384", locks=1024, threads=2, malloc=1)["instr_per_op"])

    rows = []
    for locks in (1, 1024):
        for t in (1, 6, 18):
            g = one(G, locks=locks, threads=t, variant="grow")
            same = one(G, locks=locks, threads=t, variant="fixed", buckets=g["buckets"])
            big = one(G, locks=locks, threads=t, variant="fixed", buckets=1 << 20)
            d = 1 - float(g["mops"]) / float(same["mops"])
            rows.append(["striped" if locks > 1 else "global", t, f(g["mops"]), f(same["mops"]), f(big["mops"]), pct(d)])
            V[f"grow_{locks}_{t}"] = pct(d)
            V["grow_resizes"], V["grow_buckets"] = g["resizes"], f"{int(g['buckets']):,}"
    g = one(G, locks=1024, threads=6, variant="grow")
    fx = one(G, locks=1024, threads=6, variant="fixed", buckets=g["buckets"])
    V["grow_fixed_q1"], V["grow_fixed_q3"] = f(fx["q1"]), f(fx["q3"])
    V["grow_floor"] = pct(1 - float(g["mops"]) / float(fx["q1"]))
    table("growth", "Table 13. Filling 786,432 keys: starting at 4,096 buckets and resizing, or into a fixed table. Million inserts/s.",
          ["Locks", "Threads", "Growing", "Fixed, same final size", "Fixed, 2^20 buckets", "Growth slower by"], rows)


def repeats():
    """Configurations that more than one experiment measured, and the runs behind the size-counter result."""
    keys = ("wl", "locks", "nolock", "packed", "shared", "grow", "malloc", "n", "threads", "buckets")
    raw, found = {}, {}
    for exp in ("scaling", "stripes", "padding", "sizecount", "alloc"):
        raw[exp] = list(csv.DictReader(open(sorted(glob.glob(os.path.join(ROOT, "data", "raw", exp + "_2*.csv")))[-1])))
        runs = {}
        for r in raw[exp]:
            if r["exp"] == "tput":
                runs.setdefault(tuple(r[k] for k in keys), []).append(float(r["mops"]))
        for k, v in runs.items():
            found.setdefault(k, {})[exp] = sorted(v)[len(v) // 2]
    spread = {k: max(v.values()) / min(v.values()) - 1 for k, v in found.items() if len(v) > 1}
    V["rep_configs"], V["rep_median"] = str(len(spread)), pct(sorted(spread.values())[len(spread) // 2], 1)
    V["rep_over3"], V["rep_max"] = str(sum(s > 0.03 for s in spread.values())), pct(max(spread.values()))
    worst = found[max(spread, key=spread.get)]
    if dict(zip(keys, max(spread, key=spread.get)))["threads"] != "6" or set(worst) != {"scaling", "sizecount", "alloc"}:
        raise SystemExit("the text assumes the widest repeat is update, 6 threads, in three experiments")
    for exp, v in worst.items():
        V["rep6_" + exp] = f(v)
    k18 = ("update", "1024", "0", "0", "0", "0", "0", "16384", "18", "16384")
    V["rep18_max"] = pct(spread[k18], 1)
    for t in ("6", "18"):
        for shared, tag in (("0", "own"), ("1", "sh")):
            v = [float(r["mops"]) for r in raw["sizecount"] if r["wl"] == "update" and r["threads"] == t and r["shared"] == shared]
            V[f"sc{t}_{tag}_lo"], V[f"sc{t}_{tag}_hi"] = f(min(v)), f(max(v))
    if not float(V["sc18_sh_hi"]) < float(V["sc18_own_lo"]) or not float(V["sc6_sh_hi"]) > float(V["sc6_own_lo"]):
        raise SystemExit("the text assumes size-counter runs are separate at 18 threads and overlap at 6")


def checks_and_host():
    for name, key in (("stress", "plain"), ("stress_asan", "asan"), ("stress_tsan", "tsan")):
        text = open(os.path.join(ROOT, "data", "env", name + ".log")).read()
        m = re.search(r"(\d+) multithreaded runs, (\d+) resizes during them, (\d+) checks, 0 failures", text)
        if not m or "exit 0, sanitizer reports 0" not in text:
            raise SystemExit(name + " log does not show a clean pass")
        V[f"{key}_runs"], V[f"{key}_resizes"], V[f"{key}_checks"] = m.group(1), f"{int(m.group(2)):,}", f"{int(m.group(3)) / 1e6:.0f} million"
    logs = sorted(glob.glob(os.path.join(ROOT, "data", "raw", "session_2*.log")))
    text = open(logs[-1]).read()
    swap = [float(x) / 1024 for x in re.findall(r"used = ([\d.]+)M", text)]
    stamps = re.findall(r"^(\S+) (?:start|end) ", text, flags=re.M)
    V["run_start"], V["run_end"] = stamps[0][11:16], stamps[-1][11:16]
    V["swap_gb"] = f"{min(swap):.0f}" if round(min(swap)) == round(max(swap)) else f"{min(swap):.0f} to {max(swap):.0f}"
    info = read("run_info")[0]
    V["rows"], V["thermal_rows"] = f"{int(info['raw_rows']):,}", info["thermal_rows"]


def main():
    checks_and_host()
    repeats()
    bugs_alloc_growth()
    scaling()
    stripes()
    amdahl()
    latency()
    false_sharing()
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
