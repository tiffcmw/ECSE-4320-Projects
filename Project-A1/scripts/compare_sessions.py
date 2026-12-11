"""Replication across the OS upgrade (H8): headline values of the 2026-10-06 session
(macOS 26.5.2) against the current session, computed the same way from raw data."""
import csv

import analyze
from paths import OLD_RAW, RAW


def med(folder, prefix, value, **where):
    rows = [r for r in analyze.load(prefix, folder)
            if all(r[k] == str(v) for k, v in where.items()) and r["throttled"] != "1"
            and int(r.get("minflt_timed") or 0) == 0]
    v = sorted(float(r[value]) for r in rows)
    if not v:
        return float("nan")
    n = len(v)
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2


def main():
    out = []
    for name, folder_vals in (("old", OLD_RAW), ("new", RAW)):
        vals = {
            "L1 random chase, 4 KB (ns)": med(folder_vals, "chase_random", "ns_per_load", bytes=4096),
            "random chase, 1 GB (ns)": med(folder_vals, "chase_random", "ns_per_load", bytes=1 << 30),
            "sequential chase, 1 GB (ns)": med(folder_vals, "chase_naive", "ns_per_load", bytes=1 << 30),
            "compute, plain, 1 thread (M/s)": med(folder_vals, "qos", "throughput_munits_s", exp="E2a", kind="compute", qos_req="default", policy="plain"),
            "compute, taskpolicy -b (M/s)": med(folder_vals, "qos", "throughput_munits_s", exp="E2a", kind="compute", policy="bg_b"),
        }
        vals["background slowdown (x)"] = vals["compute, plain, 1 thread (M/s)"] / vals["compute, taskpolicy -b (M/s)"]
        out.append(vals)
    rows = [{"metric": k, "oct06_macos26.5.2": f"{out[0][k]:.4g}", "current": f"{out[1][k]:.4g}",
             "difference_pct": f"{(out[1][k] / out[0][k] - 1) * 100:.1f}"} for k in out[0]]
    analyze.write_processed("replication", rows)
    for r in rows:
        print(r)


if __name__ == "__main__":
    main()
