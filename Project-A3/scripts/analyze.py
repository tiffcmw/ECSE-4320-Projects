#!/usr/bin/env python3
"""data/raw/*.csv -> data/processed/*.csv. For each experiment only the newest full session is
used. Fails if any run of a correct filter recorded a false negative."""
import csv
import glob
import math
import os
import re
import statistics as st
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw")
OUT = os.path.join(ROOT, "data", "processed")
EXPS = ["calib", "fpr", "lookup", "batch", "build", "dyn", "maxload", "drop", "baddelete", "bloomfill"]


def newest(exp):
    files = sorted(f for f in glob.glob(os.path.join(RAW, f"{exp}_*.csv"))
                   if re.fullmatch(rf"{exp}_\d{{8}}_\d{{6}}\.csv", os.path.basename(f)))
    if not files:
        raise SystemExit(f"no raw data for {exp}")
    return files[-1]


def read(path):
    return list(csv.DictReader(open(path)))


def write(name, rows):
    with open(os.path.join(OUT, name + ".csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def group(rows, keys):
    g = defaultdict(list)
    for r in rows:
        g[tuple(r[k] for k in keys)].append(r)
    return g


def med(g, name):
    return st.median(float(r[name]) for r in g)


def total(g, name):
    return sum(int(r[name]) for r in g)


def blocked_bloom_theory(bits_per_key, k, block):
    """Poisson block loads: FPR = sum_j P(j keys in the block) * (1 - (1 - 1/B)^(jk))^k"""
    lam = block / bits_per_key
    p, term, out = 0.0, math.exp(-lam), 0.0
    for j in range(0, int(lam + 12 * math.sqrt(lam) + 20)):
        out += term * (1 - (1 - 1 / block) ** (j * k)) ** k
        term *= lam / (j + 1)
    return out


def unblocked_bloom_theory(bits_per_key, k):
    return (1 - math.exp(-k / bits_per_key)) ** k


def fpr(rows):
    out = []
    for key, g in group(rows, ["filter", "n", "w", "k", "block", "bpk", "load"]).items():
        s = dict(zip(["filter", "n", "w", "k", "block", "bpk", "load"], key))
        fp, neg = total(g, "false_pos"), total(g, "negatives")
        p = fp / neg
        bpe = st.mean(int(r["bytes"]) * 8 / int(r["stored"]) for r in g)
        per = [int(r["false_pos"]) / int(r["negatives"]) for r in g]
        if s["filter"] == "bloom":
            theory = blocked_bloom_theory(bpe, int(s["k"]), int(s["block"]))
        elif s["filter"] == "xor":
            theory = 2.0 ** -int(s["w"])
        else:
            occupancy = st.mean(int(r["stored"]) for r in g) / (int(s["n"]) / float(s["load"]))
            theory = 1 - (1 - 1 / (2 ** int(s["w"]) - 1)) ** (8 * occupancy)
        s.update(trials=len(g), bpe=f"{bpe:.4f}", fpr=f"{p:.8g}", fpr_min=f"{min(per):.8g}", fpr_max=f"{max(per):.8g}",
                 ci95=f"{1.96 * math.sqrt(p * (1 - p) / neg):.3g}", theory=f"{theory:.8g}", false_pos=fp, negatives=neg,
                 false_neg=total(g, "false_neg"), failures=total(g, "failures"))
        out.append(s)
    return out


def lookup(rows):
    keys = ["filter", "n", "w", "k", "block", "bpk", "load", "share", "batch"]
    out = []
    for key, g in group(rows, keys).items():
        s = dict(zip(keys, key))
        ns = sorted(float(r["ns_per_lookup"]) for r in g)
        q = st.quantiles(ns, n=4, method="inclusive") if len(ns) > 1 else [ns[0]] * 3
        s.update(samples=len(g), bpe=f"{med(g, 'bytes') * 8 / med(g, 'stored'):.4f}", bytes=g[0]["bytes"],
                 ns=f"{st.median(ns):.4f}", ns_q1=f"{q[0]:.4f}", ns_q3=f"{q[2]:.4f}", mops=f"{1000 / st.median(ns):.2f}",
                 instructions=f"{med(g, 'instructions'):.2f}", cycles=f"{med(g, 'cycles'):.2f}", super_share=f"{med(g, 'super_share'):.3f}")
        for c in ["lat_mean", "lat_p50", "lat_p95", "lat_p99", "lat_p999", "overhead_p50", "b16_p50", "b16_p95", "b16_p99"]:
            s[c] = f"{med(g, c):.3f}"
        s.update(false_neg=total(g, "false_neg"), failures=max(int(r["failures"]) for r in g),
                 thermal=max(int(r["thermal"]) for r in g))
        out.append(s)
    return out


def build(rows):
    out = []
    for (filt, n), g in group(rows, ["filter", "n"]).items():
        v = sorted(float(r["ns_per_key"]) for r in g)
        out.append(dict(filter=filt, n=n, samples=len(g), ns_per_key=f"{st.median(v):.3f}", lo=f"{v[0]:.3f}", hi=f"{v[-1]:.3f}",
                        max_attempts=max(int(r["attempts"]) for r in g), failures=total(g, "failures"), bytes=g[0]["bytes"]))
    return out


def dyn(rows):
    out = []
    for (slots, w, load), g in group(rows, ["slots", "w", "target_load"]).items():
        att, fail = total(g, "attempts"), total(g, "failures")
        out.append(dict(slots=slots, w=w, target_load=load, trials=len(g), load_after=f"{med(g, 'load_after'):.5f}",
                        insert_ns=f"{med(g, 'insert_ns'):.3f}", delete_ns=f"{med(g, 'delete_ns'):.3f}",
                        insert_mops=f"{1000 / med(g, 'insert_ns'):.3f}", delete_mops=f"{1000 / med(g, 'delete_ns'):.3f}",
                        kicks_mean=f"{med(g, 'kicks_mean'):.4f}", kicks_p99=f"{med(g, 'kicks_p99'):.0f}",
                        kicks_max=max(int(r["kicks_max"]) for r in g), attempts=att, failures=fail, failure_rate=f"{fail / att:.6f}",
                        false_neg=total(g, "false_neg"), reinsert_lost=total(g, "reinsert_lost")))
    return out


def maxload(rows):
    out = []
    for (slots, w), g in group(rows, ["slots", "w"]).items():
        v = [float(r["first_failure_load"]) for r in g]
        out.append(dict(slots=slots, w=w, trials=len(g), mean=f"{st.mean(v):.5f}", min=f"{min(v):.5f}", max=f"{max(v):.5f}",
                        kicks_mean=f"{st.mean(float(r['kicks_mean']) for r in g):.3f}", false_neg=total(g, "false_neg")))
    return out


def drop(rows):
    return [dict(w=w, unsafe=u, nfail=f, trials=len(g), stored=total(g, "stored"), failed_inserts=int(f) * len(g),
                 false_neg=total(g, "false_neg")) for (w, u, f), g in group(rows, ["w", "unsafe", "nfail"]).items()]


def baddelete(rows):
    return [dict(w=w, trials=len(g), deletes_tried=total(g, "deletes_tried"), removed=total(g, "removed"),
                 stored=total(g, "stored"), false_neg=total(g, "false_neg")) for (w,), g in group(rows, ["w"]).items()]


def bloomfill(rows):
    return [dict(n=n, fill=fill, k=g[0]["k"], bpk=g[0]["bpk"], samples=len(g), insert_ns=f"{med(g, 'insert_ns'):.3f}",
                 insert_mops=f"{1000 / med(g, 'insert_ns'):.2f}", fpr=f"{total(g, 'false_pos') / total(g, 'negatives'):.7f}",
                 false_neg=total(g, "false_neg")) for (n, fill), g in group(rows, ["n", "fill"]).items()]


def main():
    os.makedirs(OUT, exist_ok=True)
    files = {e: newest(e) for e in EXPS}
    raw = {e: read(f) for e, f in files.items()}
    write("calib", [r for r in raw["calib"] if r["chosen"] == "1"])
    write("fpr", fpr(raw["fpr"]))
    write("lookup", lookup(raw["lookup"]))
    write("batch", lookup(raw["batch"]))
    write("build", build(raw["build"]))
    write("dyn", dyn(raw["dyn"]))
    write("maxload", maxload(raw["maxload"]))
    write("drop", drop(raw["drop"]))
    write("baddelete", baddelete(raw["baddelete"]))
    write("bloomfill", bloomfill(raw["bloomfill"]))
    # every filter used as documented must have no false negative, anywhere
    safe = sum(int(r["false_neg"]) for e in ["fpr", "lookup", "batch", "dyn", "maxload", "bloomfill"] for r in raw[e])
    safe += sum(int(r["false_neg"]) for r in raw["drop"] if r["unsafe"] == "0")
    if safe:
        raise SystemExit(f"{safe} false negatives in a correctly used filter")
    thermal = sum(int(r.get("thermal", 0)) > 0 for e in EXPS for r in raw[e])
    write("run_info", [dict(raw_rows=sum(len(v) for v in raw.values()), thermal_rows=thermal, false_neg_safe=safe,
                            files=" ".join(os.path.basename(f) for f in files.values()))])
    print(f"{sum(len(v) for v in raw.values())} raw rows; no false negatives in correct use; {thermal} rows with thermal pressure")


if __name__ == "__main__":
    main()
