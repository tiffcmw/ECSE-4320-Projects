#!/usr/bin/env python3
"""Experiment definitions and runner.

  scripts/run_exp.py                 all experiments
  scripts/run_exp.py lookup dyn      selected experiments (calibration is read from data/raw/)
  scripts/run_exp.py --quick         small subset, written to data/raw/quick/ (pipeline check)

Every bench invocation holds the benchmark lock (scripts/withlock.sh), one experiment-round at a
time. Raw rows go to data/raw/<experiment>_<session>.csv."""
import csv
import datetime
import glob
import math
import os
import random
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw")
SIZES = [1_000_000, 5_000_000, 10_000_000, 50_000_000]
SHARES = [0, 50, 90]
LOAD = 0.95
TEXTBOOK = [0.05, 0.01, 0.001]  # targets used to size Bloom with the unblocked formula
# matched-FPR groups: Bloom is calibrated to `target`; XOR and cuckoo use the widths listed
GROUPS = {"A": dict(target=0.030, xor=5, cuckoo=8), "B": dict(target=0.0076, xor=7, cuckoo=10),
          "C": dict(target=0.00095, xor=10, cuckoo=13)}


def job(**kw):
    return " ".join(f"{k}={v}" for k, v in kw.items())


def calibration(outdir):
    files = sorted(glob.glob(os.path.join(outdir, "calib_*.csv")))
    if not files:
        raise SystemExit("run the calib experiment first")
    return {float(r["target"]): (float(r["bpk"]), int(r["k"])) for r in csv.DictReader(open(files[-1])) if r["chosen"] == "1"}


def group_params(cal, g, filt):
    if filt == "bloom":
        c, k = cal[GROUPS[g]["target"]]
        return dict(filter="bloom", bpk=c, k=k, block=512)
    return dict(filter=filt, w=GROUPS[g][filt], **(dict(load=LOAD) if filt == "cuckoo" else {}))


# Each experiment returns (rounds, blocks). A block is a list of jobs that share one filter
# build; blocks are shuffled each round, and so are the jobs inside a block.
def calib(cal, quick):
    targets = ([] if quick else TEXTBOOK) + [g["target"] for g in GROUPS.values()]
    return 1, [[job(op="calib", n=1_000_000, neg=500_000 if quick else 4_000_000, target=t, block=512)] for t in targets]


def fpr(cal, quick):
    n, neg, trials = 1_000_000, 20_000_000, 3
    if quick:
        n, neg, trials = 100_000, 200_000, 1
    cfg = []
    ln2 = math.log(2)
    for c in [6, 8, 10, 12, 14, 16, 18, 20]:
        k0 = round(c * ln2)
        for k in sorted({max(1, k0 - 2), max(1, k0 - 1), k0}):  # which k is best at 512-bit blocks
            cfg.append(dict(filter="bloom", bpk=c, k=k, block=512))
        for block in [256, 1024]:  # block size alone: same bits and same k as the 512 run above
            cfg.append(dict(filter="bloom", bpk=c, k=max(1, k0 - 1), block=block))
    for p in TEXTBOOK:
        c = -math.log(p) / ln2**2
        for block in [256, 512, 1024]:
            cfg.append(dict(filter="bloom", bpk=round(c, 4), k=round(c * ln2), block=block))
    for g in GROUPS:
        cfg.append(group_params(cal, g, "bloom"))
    cfg += [dict(filter="xor", w=w) for w in range(4, 17)]
    cfg += [dict(filter="cuckoo", w=w, load=LOAD) for w in range(6, 17)]
    cfg += [dict(filter="cuckoo", w=w, load=ld) for w in [8, 12, 16] for ld in [0.5, 0.75]]
    if quick:
        cfg = cfg[::9]
    return 1, [[job(op="fpr", n=n, neg=neg, trial=t, **c)] for c in cfg for t in range(trials)]


def lookup(cal, quick):
    blocks = []
    sizes = [100_000] if quick else SIZES
    for n in sizes:
        cfg = [group_params(cal, g, f) for g in GROUPS for f in ["bloom", "xor", "cuckoo"]]
        if n in (1_000_000, 10_000_000):  # the fingerprint-width knob
            cfg += [dict(filter="xor", w=w) for w in [8, 12, 16]] + [dict(filter="cuckoo", w=w, load=LOAD) for w in [12, 16]]
        if quick:
            cfg = [group_params(cal, "B", f) for f in ["bloom", "xor", "cuckoo"]]
        # branch-free queries on the same filters: only the early exit differs
        for f in ["bloom", "cuckoo"]:
            p = group_params(cal, "B", f)
            cfg.append(dict(p, filter=f + "flat"))
        blocks += [[job(op="lookup", n=n, share=s, **c) for s in SHARES] for c in cfg]
    return (1 if quick else 3), blocks


def batch(cal, quick):
    """the same lookups timed in groups of different sizes (the timing pitfall)"""
    n = 100_000 if quick else 10_000_000
    return (1 if quick else 3), [[job(op="lookup", n=n, share=50, batch=b, **group_params(cal, "B", f)) for b in [1, 4, 16, 64, 256]]
                                 for f in ["bloom", "xor", "cuckoo"]]


def build(cal, quick):
    sizes = [100_000] if quick else SIZES
    return (1 if quick else 3), [[job(op="build", n=n, reps=1 if quick else 2, **group_params(cal, "B", f))]
                                 for n in sizes for f in ["bloom", "xor", "cuckoo"]]


def dyn(cal, quick):
    slots = [1 << 16] if quick else [1 << 20, 1 << 24]
    return (1 if quick else 3), [[job(op="dyn", slots=s, w=w, trial="{round}")] for s in slots for w in [8, 12, 16]]


def maxload(cal, quick):
    sizes = [(1 << 12, 3)] if quick else [(1 << 12, 20), (1 << 16, 20), (1 << 20, 10), (1 << 24, 5)]
    return 1, [[job(op="maxload", slots=s, w=w, trial=t)] for s, trials in sizes for w in [8, 12, 16] for t in range(trials)]


def drop(cal, quick):
    return 1, [[job(op="drop", slots=1 << 16, w=w, unsafe=u, nfail=f, trial=t)]
               for w in [8, 12, 16] for u in [0, 1] for f in [1, 10, 100] for t in range(1 if quick else 5)]


def baddelete(cal, quick):
    return 1, [[job(op="baddelete", slots=1 << 16, w=w, load=0.9, neg=100_000, trial=t)]
               for w in [8, 12, 16] for t in range(1 if quick else 5)]


def bloomfill(cal, quick):
    p = group_params(cal, "B", "bloom")
    p.pop("filter")
    sizes = [62259] if quick else [996147, 15938355]  # 0.95 x 2^20 and 2^24: the cuckoo capacities
    return (1 if quick else 3), [[job(op="bloomfill", n=n, neg=2_000_000, trial="{round}", **p)] for n in sizes]


EXPERIMENTS = dict(calib=calib, fpr=fpr, lookup=lookup, batch=batch, build=build, dyn=dyn, maxload=maxload, drop=drop,
                   baddelete=baddelete, bloomfill=bloomfill)


def main():
    quick = "--quick" in sys.argv
    names = [a for a in sys.argv[1:] if not a.startswith("--")] or list(EXPERIMENTS)
    session = ("quick_" if quick else "") + datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    outdir = os.path.join(RAW, "quick") if quick else RAW
    jobdir = os.path.join(ROOT, "build", "jobs")
    os.makedirs(outdir, exist_ok=True)
    os.makedirs(jobdir, exist_ok=True)
    log = open(os.path.join(outdir, f"session_{session}.log"), "a")

    def note(text):
        line = f"{datetime.datetime.now().isoformat(timespec='seconds')} {text}"
        print(line, flush=True)
        log.write(line + "\n")
        log.flush()

    def host():
        load = os.getloadavg()
        power = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True).stdout.splitlines()[0]
        swap = subprocess.run(["sysctl", "-n", "vm.swapusage"], capture_output=True, text=True).stdout.strip()
        return f"load={load[0]:.2f},{load[1]:.2f} {power} swap: {swap}"

    note("start " + host())
    for name in names:
        cal = {} if name == "calib" else calibration(outdir)
        rounds, blocks = EXPERIMENTS[name](cal, quick)
        for rnd in range(rounds):
            r = random.Random(1000 * rnd + len(name))
            order = [list(b) for b in blocks]
            r.shuffle(order)
            if name == "lookup":  # keep sizes together so that large builds do not interleave with small runs
                order.sort(key=lambda b: int(b[0].split(" n=")[1].split()[0]))
            for b in order:
                r.shuffle(b)
            lines = [j.replace("{round}", str(rnd)) for b in order for j in b]
            path = os.path.join(jobdir, f"{name}_{rnd}.txt")
            open(path, "w").write("\n".join(lines) + "\n")
            start = time.time()
            subprocess.run([os.path.join(ROOT, "scripts", "withlock.sh"), "/usr/bin/caffeinate", "-ims",
                            os.path.join(ROOT, "build", "bench"), path,
                            os.path.join(outdir, f"{name}_{session}.csv"), str(rnd)], check=True)
            note(f"{name} round {rnd}: {len(lines)} configs in {time.time() - start:.1f} s (including any lock wait) load={os.getloadavg()[0]:.2f}")
    note("end " + host())


if __name__ == "__main__":
    main()
