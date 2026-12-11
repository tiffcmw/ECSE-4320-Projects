"""Aggregate raw CSVs into processed CSVs: median, IQR, min, max, n per group.

Usage: analyze.py <raw_prefix> <value_col> <group_col> [<group_col> ...]
Uses the newest data/raw/<prefix>_*.csv. Rows flagged throttled=1 are excluded
and counted in `n_throttled`; rows with minor page faults in the timed region are
excluded and counted in `n_faulted`.
"""
import csv
import glob
import os
import sys
from collections import defaultdict

import numpy as np

from paths import PROCESSED, RAW, ROOT  # noqa: F401


def latest(prefix, folder=RAW):
    files = sorted(glob.glob(os.path.join(folder, f"{prefix}_[0-9]*.csv")))
    if not files:
        raise SystemExit(f"no raw file for {prefix}")
    return files[-1]


def load(prefix, folder=RAW):
    with open(latest(prefix, folder)) as f:
        return list(csv.DictReader(f))


EXTRA = ("cycles_per_load", "cycles_per_unit", "instr_per_unit", "bytes_per_cycle", "ghz", "super_share")


def on_intended_tier(r):
    """Interaction runs only: keep a repetition only if its cycles were on the intended tier
    (S and U: at least 95% on perflevel0 = Super; H and B: at most 5%)."""
    cond = r.get("cond")
    if cond not in ("S", "U", "H", "B"):
        return True
    share = float(r["super_share"])
    return share >= 0.95 if cond in ("S", "U") else share <= 0.05


def aggregate(rows, value_col, group_cols):
    groups, thr, flt = defaultdict(list), defaultdict(int), defaultdict(int)
    off, extra = defaultdict(int), defaultdict(lambda: defaultdict(list))
    for r in rows:
        key = tuple(r[c] for c in group_cols)
        if r["throttled"] == "1":
            thr[key] += 1
            continue
        if int(r.get("minflt_timed") or 0) > 0:  # page faults inside the timed region
            flt[key] += 1
            continue
        if not on_intended_tier(r):
            off[key] += 1
            continue
        groups[key].append(float(r[value_col]))
        for c in EXTRA:
            if r.get(c) not in (None, ""):
                extra[key][c].append(float(r[c]))
    out = []
    for key in sorted(set(groups) | set(thr) | set(flt) | set(off), key=lambda k: [(float(x) if x.replace('.', '', 1).isdigit() else x) for x in k]):
        v = np.array(groups.get(key, []))
        row = dict(zip(group_cols, key))
        if len(v):
            row.update(median=np.median(v), q1=np.percentile(v, 25), q3=np.percentile(v, 75),
                       min=v.min(), max=v.max(), n=len(v))
        else:
            row.update(median="", q1="", q3="", min="", max="", n=0)
        row["n_throttled"] = thr.get(key, 0)
        row["n_faulted"] = flt.get(key, 0)
        row["n_offtier"] = off.get(key, 0)
        for c in EXTRA:
            if any(c in r for r in rows[:1]):
                row[c] = np.median(extra[key][c]) if extra[key][c] else ""
        out.append(row)
    return out


def write_processed(prefix, rows, name=None):
    os.makedirs(PROCESSED, exist_ok=True)
    path = os.path.join(PROCESSED, f"{name or prefix}.csv")
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    return path


def main():
    prefix, value_col, group_cols = sys.argv[1], sys.argv[2], sys.argv[3:]
    p = write_processed(prefix, aggregate(load(prefix), value_col, group_cols))
    print("wrote", p)


if __name__ == "__main__":
    main()
