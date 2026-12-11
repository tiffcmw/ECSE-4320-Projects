#!/usr/bin/env python3
"""Experiment definitions and runner.

  scripts/run_exp.py                 all experiments
  scripts/run_exp.py fs latency      selected experiments
  scripts/run_exp.py --quick         small subset, written to data/raw/quick/ (pipeline check)

Each repetition runs every configuration of an experiment once, in a shuffled order, so that the
strategies being compared are interleaved. The benchmark lock is held for at most about BLOCK_S
seconds at a time. Raw rows go to data/raw/<experiment>_<session>.csv."""
import contextlib
import datetime
import os
import random
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw")
BENCH = os.path.join(ROOT, "build", "bench")
LOCK = "/tmp/ecse4320-bench.lock"
BLOCK_S = 60

SIZES = [1 << 14, 1 << 17, 1 << 20]
THREADS = [1, 2, 4, 6, 8, 12, 16, 18]
GLOBAL, STRIPED = 1, 1024
WORKLOADS = ["lookup", "update", "mixed"]


def cfg(**kw):
    return [f"{k}={v}" for k, v in kw.items()]


def scaling():
    out = [cfg(exp="tput", wl=w, n=n, threads=t, locks=l) for w in WORKLOADS for n in SIZES for t in THREADS for l in (GLOBAL, STRIPED)]
    # capacity control: the same lookups with no locking (safe, nothing writes)
    out += [cfg(exp="tput", wl="lookup", n=n, threads=t, locks=STRIPED, nolock=1) for n in SIZES for t in THREADS]
    return 5, out


def insert():
    return 5, [cfg(exp="insert", n=n, threads=t, locks=l) for n in SIZES for t in THREADS for l in (GLOBAL, STRIPED)]


def latency():
    return 3, [cfg(exp="lat", wl=w, n=n, threads=t, locks=l) for w in WORKLOADS for n in SIZES for t in (1, 6, 18) for l in (GLOBAL, STRIPED)]


def stripes():
    return 5, [cfg(exp=e, wl="mixed", n=n, threads=t, locks=l) for e in ("tput", "contend") for n in (1 << 14, 1 << 20)
               for t in (6, 18) for l in (1, 4, 16, 64, 256, 1024, 4096)]


def fs():
    return 5, [cfg(exp="fs", spacing=s, threads=t, kind=k) for s in (8, 32, 64, 128, 256) for t in (1, 2, 4, 6, 12, 18) for k in ("rmw", "plain")]


def padding():
    """stripe locks one per 128 B line, or packed back to back"""
    return 9, [cfg(exp="tput", wl=w, n=1 << 14, threads=t, locks=l, packed=p)
               for w in ("lookup", "mixed") for t in (6, 18) for l in (16, 1024) for p in (0, 1)]


def sizecount():
    """a count per stripe, or one shared atomic size counter"""
    return 9, [cfg(exp="tput", wl=w, n=1 << 14, threads=t, locks=STRIPED, shared=s) for w in ("update", "mixed") for t in (1, 6, 18) for s in (0, 1)]


def alloc():
    """per-thread node cache against malloc, in the workloads that allocate"""
    return 5, [cfg(exp="tput", wl=w, n=n, threads=t, locks=l, malloc=m) for w in ("update", "mixed") for n in (1 << 14, 1 << 20)
               for t in (1, 2, 4, 6, 8, 18) for l in (GLOBAL, STRIPED) for m in (0, 1)]


def growth():
    """fill from 4096 buckets with resizing, or into a fixed table (same final size, or load 1)"""
    n = 3 << 18  # 786432: clear of the resize threshold, so both strategies end at the same size
    return 5, [cfg(exp="insert", n=n, threads=t, locks=l, **v) for t in (1, 6, 18) for l in (GLOBAL, STRIPED)
               for v in (dict(grow=1), dict(buckets=1 << 19), dict(buckets=1 << 20))]


EXPERIMENTS = dict(scaling=scaling, insert=insert, latency=latency, stripes=stripes, fs=fs, padding=padding,
                   sizecount=sizecount, growth=growth, alloc=alloc)


@contextlib.contextmanager
def bench_lock():
    waited = 0
    while True:
        try:
            os.mkdir(LOCK)
            break
        except FileExistsError:
            if waited == 0:
                print("[lock] waiting for", LOCK, flush=True)
            time.sleep(5)
            waited += 5
            if waited > 3600:
                raise SystemExit("gave up waiting for the benchmark lock")
    try:
        yield
    finally:
        os.rmdir(LOCK)


def main():
    quick = "--quick" in sys.argv
    names = [a for a in sys.argv[1:] if not a.startswith("--")] or list(EXPERIMENTS)
    session = ("quick_" if quick else "") + datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    outdir = os.path.join(RAW, "quick") if quick else RAW
    os.makedirs(outdir, exist_ok=True)
    log = open(os.path.join(outdir, f"session_{session}.log"), "a")
    header = subprocess.run([BENCH, "--header"], capture_output=True, text=True, check=True).stdout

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
        reps, configs = EXPERIMENTS[name]()
        if quick:
            reps, configs = 1, configs[:: max(1, len(configs) // 12)]
        jobs = []
        for rep in range(reps):
            order = list(configs)
            random.Random(1000 * rep + len(name)).shuffle(order)
            jobs += [c + [f"rep={rep}"] + (["dur=50", "warm=20"] if quick else []) for c in order]
        start, i = time.time(), 0
        with open(os.path.join(outdir, f"{name}_{session}.csv"), "w") as out:
            out.write(header)
            while i < len(jobs):
                with bench_lock():
                    t0 = time.time()
                    while i < len(jobs) and time.time() - t0 < BLOCK_S:
                        p = subprocess.run([BENCH, *jobs[i]], capture_output=True, text=True, timeout=300)
                        if p.returncode != 0:
                            raise SystemExit(f"bench failed ({p.returncode}) for {jobs[i]}: {p.stderr}{p.stdout}")
                        out.write(p.stdout)
                        i += 1
                    out.flush()
                time.sleep(0.2)
        note(f"{name}: {len(jobs)} runs in {time.time() - start:.0f} s load={os.getloadavg()[0]:.2f}")
    note("end " + host())


if __name__ == "__main__":
    main()
