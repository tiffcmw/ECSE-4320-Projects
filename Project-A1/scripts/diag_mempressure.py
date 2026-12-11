#!/usr/bin/env python3
"""Diagnostic added AFTER the main run (not a pre-registered experiment).

The 36-thread memory-bound runs retired tens to hundreds of instructions per
load instead of about 3. This varies the per-thread buffer size at fixed thread
counts, to separate oversubscription (36 threads on 18 cores) from total memory
footprint, and records system paging counters around each invocation.
"""
import csv
import os
import random
import re
import statistics
import subprocess
from datetime import datetime

from paths import BUILD, OUT
from runlib import thermal_state

VM_KEYS = ["Decompressions", "Compressions", "Swapins", "Swapouts"]


def vm_counts():
    text = subprocess.run(["vm_stat"], capture_output=True, text=True).stdout
    return {k: int(re.search(rf"{k}:\s+(\d+)", text).group(1)) for k in VM_KEYS}


def swap_used_mb():
    text = subprocess.run(["sysctl", "-n", "vm.swapusage"], capture_output=True, text=True).stdout
    return float(re.search(r"used = ([\d.]+)M", text).group(1))


def main():
    configs = [(18, 64), (18, 256), (36, 64), (36, 256)]  # (threads, MB per thread)
    out_dir = os.path.join(OUT, "data", "diagnostics")
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"mempressure_{datetime.now():%Y%m%d_%H%M%S}.csv")
    rng = random.Random(1)
    with open(path, "w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["round", "threads", "mb_per_thread", "total_gb", "instr_per_load",
                         "munits_s_per_thread", "cpu_over_wall", "swap_used_mb_before"]
                        + [k.lower() for k in VM_KEYS] + ["power_thermal"])
        for rnd in range(3):
            order = configs[:]
            rng.shuffle(order)
            for threads, mb in order:
                swap, before = swap_used_mb(), vm_counts()
                res = subprocess.run(
                    [os.path.join(BUILD, "qos_loop"), "--header", "--kind", "mem",
                     "--threads", str(threads), "--qos", "default",
                     "--bytes", str(mb << 20), "--reps", "5"],
                    capture_output=True, text=True, check=True)
                after = vm_counts()
                rows = list(csv.DictReader(res.stdout.strip().splitlines()))
                med = lambda c: statistics.median(float(r[c]) for r in rows)
                writer.writerow([rnd, threads, mb, f"{threads * mb / 1024:.2f}",
                                 f"{med('instr_per_unit'):.2f}", f"{med('throughput_munits_s'):.3f}",
                                 f"{med('cpu_over_wall'):.3f}", swap]
                                + [after[k] - before[k] for k in VM_KEYS] + [thermal_state()[0]])
                fh.flush()
                print(rnd, threads, mb, f"instr/load={med('instr_per_unit'):.2f}",
                      f"M/s={med('throughput_munits_s'):.3f}", flush=True)
    print("wrote", path)


if __name__ == "__main__":
    main()
