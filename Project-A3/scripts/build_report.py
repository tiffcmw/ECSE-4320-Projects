#!/usr/bin/env python3
"""report_src/REPORT.template.md + data/processed -> report_src/REPORT.md.

Every measured number in the report comes from here: {{name}} is a value computed from
data/processed, {{table:name}} a generated table. The build fails on an unknown name, an unused
table, or an en or em dash. (Same scheme as Projects A1 and A2.)"""
import csv
import math
import os
import re

from plot import GROUPS, group_of

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROC = os.path.join(ROOT, "data", "processed")
SIZES = ["1000000", "5000000", "10000000", "50000000"]
NAMES = {"bloom": "Blocked Bloom", "xor": "XOR", "cuckoo": "Cuckoo", "bloomflat": "Bloom, branch-free",
         "cuckooflat": "Cuckoo, branch-free"}
V, T = {}, {}


def read(name):
    return list(csv.DictReader(open(os.path.join(PROC, name + ".csv"))))


F, L, B, BU, D, M, DR, BD, BF = [read(n) for n in
                                 ("fpr", "lookup", "batch", "build", "dyn", "maxload", "drop", "baddelete", "bloomfill")]
CAL = {float(r["target"]): r for r in read("calib")}
INFO = read("run_info")[0]


def one(rows, **kw):
    def ok(r):
        for k, v in kw.items():
            if isinstance(v, str):
                if r[k] != v:
                    return False
            elif abs(float(r[k]) - v) > 1e-9 * max(1, abs(v)) + 1e-6:
                return False
        return True
    out = [r for r in rows if ok(r)]
    if len(out) != 1:
        raise SystemExit(f"{kw}: {len(out)} matches")
    return out[0]


def f(x):
    """three significant figures without exponent notation"""
    x = float(x)
    if x == 0:
        return "0"
    if x >= 100:
        return f"{x:,.0f}"
    if x >= 10:
        return f"{x:.1f}"
    if x >= 1:
        return f"{x:.2f}"
    return f"{x:.3g}"


def pct(x, digits=3):
    return f"{100 * float(x):.{digits}g}%"


def table(name, caption, header, rows):
    md = [f'<div class="cap tcap">{caption}</div>', "", "| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    md += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    T[name] = "\n".join(md)


def look(n, kind, share, group="B"):
    """a lookup row: kind is bloom, xor, cuckoo, bloomflat or cuckooflat"""
    rows = [r for r in L if r["n"] == str(n) and r["filter"] == kind and r["share"] == str(share)
            and (kind.endswith("flat") or group_of(r, CAL) == group)]
    if len(rows) != 1:
        raise SystemExit(f"lookup {n} {kind} {share} {group}: {len(rows)}")
    return rows[0]


def fpr_row(filt, group):
    rows = [r for r in F if r["filter"] == filt and r["n"] == "1000000" and group_of(r, CAL) == group]
    if len(rows) != 1:
        raise SystemExit(f"fpr {filt} {group}: {len(rows)}")
    return rows[0]


def groups():
    rows = []
    for g in GROUPS:
        for filt in ("xor", "cuckoo", "bloom"):
            r = fpr_row(filt, g)
            params = f"{r['w']}-bit" if filt == "xor" else f"{r['w']}-bit, load 0.95" if filt == "cuckoo" \
                else f"{float(r['bpk']):.2f} bits/key, k = {r['k']}"
            rows.append([g, NAMES[filt], params, f"{float(r['bpe']):.2f}", pct(r["fpr"]), pct(r["theory"])])
            V[f"bpe_{filt}_{g}"], V[f"fpr_{filt}_{g}"] = f"{float(r['bpe']):.2f}", pct(r["fpr"])
        got = [float(fpr_row(x, g)["fpr"]) for x in ("xor", "cuckoo", "bloom")]
        V[f"spread_{g}"] = f"{100 * (max(got) / min(got) - 1):.0f}%"
    table("groups", "Table 3. The matched-FPR groups (1M keys; FPR from 3 filter seeds x 20M independent negatives). Model: "
          "2^-w (XOR), 1 - (1 - 1/(2^f - 1))^(8 load) (cuckoo), Poisson block loads (blocked Bloom).",
          ["Group", "Filter", "Parameters", "Bits per entry", "Measured FPR", "Model"], rows)
    dev = [abs(float(r["fpr"]) / float(r["theory"]) - 1) for r in F if int(r["false_pos"]) >= 1000]
    V["model_dev"], V["model_n"] = f"{100 * max(dev):.1f}%", str(len(dev))
    V["fpr_configs"] = str(len(F))
    for w in (6, 7):
        r = one(F, filter="cuckoo", w=w, load=0.95)
        V[f"ck{w}_fail"], V[f"ck{w}_fpr"] = r["failures"], pct(r["fpr"])
    V["xor4_fpr"] = pct(one(F, filter="xor", w=4)["fpr"])
    r = one(F, filter="xor", w=16)
    V["xor16_fpr"], V["xor16_bpe"] = pct(r["fpr"], 2), f"{float(r['bpe']):.1f}"


def textbook():
    rows = []
    for p in (0.05, 0.01, 0.001):
        c = round(-math.log(p) / math.log(2) ** 2, 4)
        cells = [pct(p), f"{c:.2f}", str(round(-math.log(p) / math.log(2)))]
        for block in (256, 512, 1024):
            r = [x for x in F if x["filter"] == "bloom" and x["block"] == str(block) and abs(float(x["bpk"]) - c) < 1e-3][0]
            ratio = float(r["fpr"]) / p
            cells.append(f"{pct(r['fpr'])} ({ratio:.2f}x)")
            V[f"tb_{block}_{pct(p)}"] = f"{ratio:.2f}"
        cal = float(CAL[p]["bpk"])
        V[f"cal_extra_{pct(p)}"] = f"{100 * (cal / c - 1):.0f}%"
        V[f"cal_{pct(p)}"] = f"{cal:.2f}"
        cells.append(f"{cal:.2f} (+{V[f'cal_extra_{pct(p)}']})")
        rows.append(cells)
    table("textbook", "Table 4. Blocked Bloom sized with the unblocked formula (bits per key and k from the target), and the "
          "bits per key that 512-bit blocks need to actually reach the target (calibrated).",
          ["Target", "Formula bits/key", "k", "Achieved, 256-bit", "Achieved, 512-bit", "Achieved, 1024-bit",
           "Calibrated, 512-bit"], rows)


def width():
    rows = []
    for filt in ("xor", "cuckoo"):
        for w in (8, 12, 16):
            fr = one(F, filter=filt, w=w, load=0.95) if filt == "cuckoo" else one(F, filter="xor", w=w)
            cells = [NAMES[filt], w, f"{float(fr['bpe']):.2f}", pct(fr["fpr"])]
            for n in ("1000000", "10000000"):
                r = one(L, filter=filt, n=n, w=w, share=50, load=0.95)
                cells += [f(r["mops"]), f(r["lat_p99"]), f"{int(r['bytes']) / 2**20:.1f}"]
                V[f"w_{filt}_{w}_{int(n) // 10**6}"] = f(r["mops"])
            rows.append(cells)
    table("width", "Table 5. Fingerprint width at 50% negative lookups: throughput (million/s), p99 (ns) and filter size.",
          ["Filter", "Bits", "Bits per entry", "FPR", "1M: M/s", "p99", "MB", "10M: M/s", "p99", "MB"], rows)


def lookup():
    rows = []
    for n in SIZES:
        for filt in ("bloom", "xor", "cuckoo"):
            got = [look(n, filt, s) for s in (0, 50, 90)]
            rows.append([f"{int(n) // 10**6}M", NAMES[filt], *[f(r["mops"]) for r in got],
                         *[f"{float(r['lat_p95']):.0f} / {float(r['lat_p99']):.0f}" for r in got]])
    table("lookup", "Table 6. Group B (FPR about 0.76%), one thread. Throughput in million lookups/s with overlapping lookups; "
          "p95 / p99 in ns of the mean over a batch of 64 serialized lookups.",
          ["Keys", "Filter", "M/s 0% neg", "50%", "90%", "p95 / p99, 0%", "50%", "90%"], rows)
    for n in SIZES:
        m = int(n) // 10**6
        for kind in ("bloom", "xor", "cuckoo", "bloomflat", "cuckooflat"):
            for s in (0, 50, 90):
                r = look(n, kind, s)
                V[f"m_{kind}_{m}_{s}"] = f(r["mops"])
                V[f"p50_{kind}_{m}_{s}"] = f"{float(r['lat_p50']):.0f}"
                V[f"p99_{kind}_{m}_{s}"] = f"{float(r['lat_p99']):.0f}"
                V[f"cyc_{kind}_{m}_{s}"] = f(r["cycles"])
                V[f"ins_{kind}_{m}_{s}"] = f(r["instructions"])
    mops = lambda n, k, s: float(look(n, k, s)["mops"])
    flat = lambda k, n: [mops(n, k, s) for s in (0, 50, 90)]
    V["xor_flat_spread"] = f"{100 * max(max(flat('xor', n)) / min(flat('xor', n)) - 1 for n in SIZES):.1f}%"
    V["flat_spread"] = f"{100 * max(max(flat(k, n)) / min(flat(k, n)) - 1 for k in ('bloomflat', 'cuckooflat') for n in SIZES):.1f}%"
    V["ck_neg_gain"] = f"{mops('1000000', 'cuckoo', 90) / mops('1000000', 'cuckoo', 0):.1f}"
    V["bl_neg_loss"] = f"{mops('1000000', 'bloom', 0) / mops('1000000', 'bloom', 90):.1f}"
    V["x_over_bl_50_lo"] = f"{min(mops('50000000', 'xor', s) / mops('50000000', 'bloom', s) for s in (0, 50, 90)):.1f}"
    V["x_over_bl_50_hi"] = f"{max(mops('50000000', 'xor', s) / mops('50000000', 'bloom', s) for s in (0, 50, 90)):.1f}"
    V["bflat_gain_1"] = f"{mops('1000000', 'bloomflat', 90) / mops('1000000', 'bloom', 90):.1f}"
    gap = mops("50000000", "xor", 90) - mops("50000000", "bloom", 90)
    V["gap_closed"] = f"{100 * (mops('50000000', 'bloomflat', 90) - mops('50000000', 'bloom', 90)) / gap:.0f}%"
    V["ckflat_gain_0"] = f"{mops('1000000', 'cuckooflat', 0) / mops('1000000', 'cuckoo', 0):.1f}"
    lat = lambda k: float(look("50000000", k, 50)["lat_p50"])
    V["lat_ratio_xor"], V["lat_ratio_ck"] = f"{lat('xor') / lat('bloom'):.2f}", f"{lat('cuckoo') / lat('bloom'):.2f}"
    main = [r for r in L if not r["filter"].endswith("flat")]
    V["p99_over_p50"] = f"{max(float(r['lat_p99']) / float(r['lat_p50']) for r in L):.2f}"
    ov = sorted(float(r["overhead_p50"]) for r in L)
    V["overhead"] = f"{ov[len(ov) // 2]:.0f}"
    # does XOR have the highest throughput in every matched configuration?
    worst = 1e9
    for n in SIZES:
        for g in GROUPS:
            for s in (0, 50, 90):
                x = float(look(n, "xor", s, g)["mops"])
                worst = min(worst, x / max(float(look(n, k, s, g)["mops"]) for k in ("bloom", "cuckoo")))
    V["xor_min_lead"] = f"{worst:.2f}"
    V["xor_flat_lead"] = f"{min(mops(n, 'xor', s) / max(mops(n, 'bloomflat', s), mops(n, 'cuckooflat', s)) for n in SIZES for s in (0, 50, 90)):.2f}"
    V["fail_50_A"] = look("50000000", "cuckoo", 0, "A")["failures"]
    V["fail_50_C"] = look("50000000", "cuckoo", 0, "C")["failures"]
    V["lookup_configs"] = str(len(main))

    # how far the group B, 1M figures carry to other groups and sizes
    at = lambda n, k, s, g="B": float(look(n, k, s, g)["mops"])
    bl = {(g, n): at(n, "bloom", 0, g) / at(n, "bloom", 90, g) for g in GROUPS for n in SIZES}
    ck = {(g, n): at(n, "cuckoo", 90, g) / at(n, "cuckoo", 0, g) for g in GROUPS for n in SIZES}
    for tag, d in (("bl", bl), ("ck", ck)):
        V[f"{tag}_all_lo"], V[f"{tag}_all_hi"] = f"{min(d.values()):.1f}", f"{max(d.values()):.1f}"
        for n in SIZES:
            V[f"{tag}_B_{int(n) // 10**6}"] = f"{d[('B', n)]:.1f}"
    slow = [(g, int(n) // 10**6) for g in GROUPS for n in SIZES if min((0, 50, 90), key=lambda s: at(n, "bloom", s, g)) != 90]
    if slow != [("C", 50)]:
        raise SystemExit(f"text says Bloom is slowest at 90% except in group C at 50M; data: {slow}")
    V["xor_spread_all"] = f"{100 * max(max(v) / min(v) - 1 for v in ([at(n, 'xor', s, g) for s in (0, 50, 90)] for g in GROUPS for n in SIZES)):.1f}%"
    xb = [at("50000000", "xor", s, g) / at("50000000", "bloom", s, g) for g in GROUPS for s in (0, 50, 90)]
    V["xb_all_lo"], V["xb_all_hi"] = f"{min(xb):.1f}", f"{max(xb):.1f}"
    p50 = lambda k, s, g: float(look("50000000", k, s, g)["lat_p50"])
    V["lat_ratio_all"] = f"{max(p50(k, s, g) / p50('bloom', s, g) for k in ('xor', 'cuckoo') for s in (0, 50, 90) for g in GROUPS):.2f}"
    for n in SIZES:
        sizes = [int(look(n, k, 50)["bytes"]) / 1e6 for k in ("bloom", "xor", "cuckoo")]
        V[f"size_lo_{int(n) // 10**6}"], V[f"size_hi_{int(n) // 10**6}"] = f(min(sizes)), f(max(sizes))
    for k in ("bloom", "xor", "cuckoo"):
        V[f"overlap_{k}"] = f"{p50(k, 50, 'B') * at('50000000', k, 50) / 1000:.0f}"

    rows = []
    for n in ("1000000", "50000000"):
        for kind in ("bloom", "bloomflat", "cuckoo", "cuckooflat", "xor"):
            got = [look(n, kind, s) for s in (0, 50, 90)]
            rows.append([f"{int(n) // 10**6}M", NAMES[kind], *[f(r["mops"]) for r in got],
                         f(got[2]["instructions"]), f(got[2]["cycles"])])
    table("flat", "Table 7. Early-exit against branch-free queries on identical filters and query streams (group B).",
          ["Keys", "Query", "M/s 0% neg", "50%", "90%", "Instructions, 90%", "Cycles, 90%"], rows)

    rows = []
    for g in ("A", "C"):
        for n in SIZES:
            for filt in ("bloom", "xor", "cuckoo"):
                got = [look(n, filt, s, g) for s in (0, 50, 90)]
                rows.append([g, f"{int(n) // 10**6}M", NAMES[filt], *[f(r["mops"]) for r in got],
                             *[f"{float(r['lat_p95']):.0f} / {float(r['lat_p99']):.0f}" for r in got]])
    table("latAC", "Table 15. Groups A (FPR about 3%) and C (about 0.095%), as Table 6.",
          ["Group", "Keys", "Filter", "M/s 0%", "50%", "90%", "p95 / p99, 0%", "50%", "90%"], rows)


def dynamic():
    rows = []
    for load in (0.05, 0.2, 0.5, 0.8, 0.9, 0.95, 0.96, 0.97):
        cells = [f"{load:.2f}"]
        for slots in (1 << 20, 1 << 24):
            r = one(D, slots=slots, w=12, target_load=load)
            cells += [f(r["insert_mops"]), f(r["delete_mops"]), f(r["kicks_mean"]), r["kicks_p99"], pct(r["failure_rate"], 2)]
        rows.append(cells)
    table("dyn", "Table 8. Cuckoo filter, 12-bit fingerprints, median of 3 trials. Rates in million/s, evictions per insert "
          "(mean and p99), and the share of inserts that failed. Each point is a window of 1% of capacity; the insert rate and the eviction statistics include failed attempts "
          "(500 evictions each). Left: 1M slots; right: 16M slots.",
          ["Load", "Insert", "Delete", "Evict", "p99", "Failed", "Insert", "Delete", "Evict", "p99", "Failed"], rows)
    for slots, tag in ((1 << 20, "s"), (1 << 24, "b")):
        for load in (0.2, 0.5, 0.9, 0.95, 0.97):
            r = one(D, slots=slots, w=12, target_load=load)
            k = f"{tag}{int(round(load * 100))}"
            V[f"ins_{k}"], V[f"del_{k}"], V[f"kick_{k}"] = f(r["insert_mops"]), f(r["delete_mops"]), f(r["kicks_mean"])
    V["ins_drop"] = f"{float(one(D, slots=1 << 20, w=12, target_load=0.5)['insert_mops']) / float(one(D, slots=1 << 20, w=12, target_load=0.95)['insert_mops']):.0f}"
    V["ins_drop_big"] = f"{float(one(D, slots=1 << 24, w=12, target_load=0.5)['insert_mops']) / float(one(D, slots=1 << 24, w=12, target_load=0.95)['insert_mops']):.0f}"
    V["del_drop"] = f"{float(one(D, slots=1 << 20, w=12, target_load=0.2)['delete_mops']) / float(one(D, slots=1 << 20, w=12, target_load=0.95)['delete_mops']):.1f}"
    for w in (8, 12, 16):
        V[f"fail97_{w}"] = pct(one(D, slots=1 << 24, w=w, target_load=0.97)["failure_rate"], 2)

    raw = os.path.join(ROOT, "data", "raw")
    name = sorted(x for x in os.listdir(raw) if re.fullmatch(r"dyn_\d{8}_\d{6}\.csv", x))[-1]
    V["reinsert_lost"] = str(sum(int(r["reinsert_lost"]) for r in csv.DictReader(open(os.path.join(raw, name)))))

    rows = []
    for slots in (1 << 12, 1 << 16, 1 << 20, 1 << 24):
        cells = [f"{slots:,}"]
        for w in (8, 12, 16):
            r = one(M, slots=slots, w=w)
            cells.append(f"{float(r['mean']):.3f} ({float(r['min']):.3f} to {float(r['max']):.3f})")
            V[f"ml_{slots}_{w}"] = f"{float(r['mean']):.3f}"
        rows.append(cells + [one(M, slots=slots, w=8)["trials"]])
    table("maxload", "Table 9. Load factor at the first failed insert: mean (range) over the trials.",
          ["Slots", "8-bit", "12-bit", "16-bit", "Trials"], rows)
    V["ml_lo"] = f"{min(float(r['min']) for r in M if r['w'] != '8'):.3f}"
    V["ml_hi"] = f"{max(float(r['max']) for r in M if r['w'] != '8'):.3f}"

    rows = []
    small, big = "996147", "15938355"
    for fill in (0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0):
        a, b = one(BF, n=small, fill=fill), one(BF, n=big, fill=fill)
        rows.append([f"{fill:.2f}", f(a["insert_mops"]), f(b["insert_mops"]), pct(a["fpr"]), pct(b["fpr"])])
        V[f"bf_fpr_{int(fill * 100)}"] = pct(a["fpr"])
    table("bloomfill", "Table 10. Blocked Bloom filled past its design size (group B parameters).",
          ["Keys / design", "Insert M/s, 1M", "Insert M/s, 16M", "FPR, 1M", "FPR, 16M"], rows)
    for tag, n in (("small", small), ("big", big)):
        rates = [float(r["insert_mops"]) for r in BF if r["n"] == n]
        V[f"bf_ins_{tag}"] = f"{f(min(rates))} to {f(max(rates))}"


def build():
    rows = []
    for n in SIZES:
        cells = [f"{int(n) // 10**6}M"]
        for filt in ("bloom", "xor", "cuckoo"):
            r = one(BU, filter=filt, n=n)
            cells.append(f(r["ns_per_key"]))
            V[f"build_{filt}_{int(n) // 10**6}"] = f(r["ns_per_key"])
        cells.append(one(BU, filter="xor", n=n)["max_attempts"])
        rows.append(cells)
    table("build", "Table 11. Construction cost in ns per key (median of 6; group B). The cuckoo filter is filled to load 0.95.",
          ["Keys", "Blocked Bloom", "XOR", "Cuckoo", "XOR peeling attempts (max)"], rows)
    V["xor_rebuild_s"] = f"{float(one(BU, filter='xor', n='50000000')['ns_per_key']) * 50e6 / 1e9:.1f}"
    for filt in ("bloom", "xor", "cuckoo"):
        at = lambda n: float(one(BU, filter=filt, n=n)["ns_per_key"])
        V[f"grow5_{filt}"], V[f"grow50_{filt}"] = f"{at('5000000') / at('1000000'):.1f}", f"{at('50000000') / at('1000000'):.1f}"
    V["xor_build_growth"] = f"{float(one(BU, filter='xor', n='50000000')['ns_per_key']) / float(one(BU, filter='xor', n='1000000')['ns_per_key']):.1f}"


def pitfalls():
    rows = []
    for w in (8, 12, 16):
        safe = sum(int(r["false_neg"]) for r in DR if r["w"] == str(w) and r["unsafe"] == "0")
        bad = sum(int(r["false_neg"]) for r in DR if r["w"] == str(w) and r["unsafe"] == "1")
        fails = sum(int(r["failed_inserts"]) for r in DR if r["w"] == str(w) and r["unsafe"] == "1")
        d = one(BD, w=w)
        rows.append([w, f"{fails:,}", f"{bad:,}", safe, f"{int(d['deletes_tried']):,}", f"{int(d['removed']):,}", f"{int(d['false_neg']):,}"])
        V[f"drop_{w}"], V[f"drop_fails_{w}"] = f"{bad:,}", f"{fails:,}"
        V[f"bd_removed_{w}"], V[f"bd_fn_{w}"] = f"{int(d['removed']):,}", f"{int(d['false_neg']):,}"
    table("pitfall", "Table 12. False negatives from two misuses (65,536-slot tables, 5 trials each). Left: failed inserts "
          "while filling until 1, 10 or 100 inserts had failed (summed). Right: deleting 100,000 never-inserted keys per trial at load 0.9.",
          ["Bits", "Failed inserts", "False negatives, victim dropped", "False negatives, rolled back",
           "Bad deletes tried", "Reported success", "False negatives"], rows)
    rows = []
    for b in (1, 4, 16, 64, 256):
        cells = [b]
        for filt in ("bloom", "xor", "cuckoo"):
            r = one(B, filter=filt, batch=b)
            cells += [f"{float(r['lat_mean']):.1f}", f"{float(r['lat_p99']):.1f}"]
            V[f"bt_{filt}_{b}_mean"], V[f"bt_{filt}_{b}_p99"] = f"{float(r['lat_mean']):.1f}", f"{float(r['lat_p99']):.1f}"
            V[f"bt_{filt}_{b}_p50"] = f"{float(r['lat_p50']):.1f}"
        rows.append(cells)
    mean = lambda b: float(one(B, filter="xor", batch=b)["lat_mean"])
    V["xor_b1_ratio"], V["xor_b16_off"], V["xor_b64_off"] = f"{mean(1) / mean(256):.1f}", f"{mean(16) - mean(256):.1f}", f"{mean(64) - mean(256):.1f}"
    table("batch", "Table 13. The same lookups (10M keys, group B, 50% negative) timed in batches of different size, ns per lookup.",
          ["Batch", "Bloom mean", "p99", "XOR mean", "p99", "Cuckoo mean", "p99"], rows)


def host():
    raw = os.path.join(ROOT, "data", "raw")
    logs = sorted(x for x in os.listdir(raw) if re.fullmatch(r"session_\d{8}_\d{6}\.log", x))
    text = open(os.path.join(raw, logs[-1])).read()
    swap = [float(x) / 1024 for x in re.findall(r"used = ([\d.]+)M", text)]
    load = [float(x) for x in re.findall(r"load=([\d.]+)", text)]
    V["swap_gb"] = f"{min(swap):.0f}" if round(min(swap)) == round(max(swap)) else f"{min(swap):.0f} to {max(swap):.0f}"
    V["load_lo"], V["load_hi"] = f"{min(load):.1f}", f"{max(load):.1f}"
    stamps = re.findall(r"^(\S+) (?:start|end) ", text, flags=re.M)
    V["run_start"], V["run_end"] = stamps[0][11:16], stamps[-1][11:16]


def main():
    host()
    groups()
    textbook()
    width()
    lookup()
    dynamic()
    build()
    pitfalls()
    V["rows"], V["thermal_rows"] = f"{int(INFO['raw_rows']):,}", INFO["thermal_rows"]
    log = open(os.path.join(ROOT, "data", "env", "test_filters.log")).read()
    V["tests"] = f"{int(re.search(r'(\d+) checks, 0 failures', log).group(1)):,}"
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
