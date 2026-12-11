#!/usr/bin/env python3
"""Experiment definitions and runner.

  scripts/run_exp.py                 all experiments, 3 shuffled rounds of 3 samples
  scripts/run_exp.py breakeven tile  selected experiments
  scripts/run_exp.py --quick         one round, one sample, small subset (pipeline check)

Every bench invocation holds the benchmark lock (scripts/withlock.sh), one experiment-round
at a time. Raw rows are appended to data/raw/<experiment>_<session>.csv."""
import datetime
import os
import random
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
THREADS = [1, 2, 4, 6, 8, 12, 18]
DENSITIES = [0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.5]


def job(**kw):
    return " ".join(f"{k}={v}" for k, v in kw.items())


def peaks():
    for t in [1, 6, 18]:
        for impl in ["simd", "scalar"]:
            yield job(op="fma", threads=t, impl=impl)
    for t in THREADS:
        for op in ["read", "triad"]:
            yield job(op=op, threads=t, size=1 << 28)
    for p in range(14, 29):  # 16 KB .. 256 MB, one thread
        yield job(op="read", threads=1, size=1 << p)


# shapes used for the speedup study: (label, m, n, k, density)
SPEED_CASES = [("dense", 2048, 2048, 2048, 1.0), ("sparse", 2048, 2048, 256, 0.05),
               ("sparse", 16384, 16384, 256, 0.01), ("sparse", 16384, 16384, 1, 0.01)]


def speedup():
    for op, m, n, k, d in SPEED_CASES:
        for t in THREADS:
            for impl in ["scalar", "simd"]:
                if op == "sparse" and k == 1 and impl == "simd":
                    impl = "gather"  # the only NEON option for one column
                yield job(op=op, m=m, n=n, k=k, d=d, threads=t, impl=impl)
        yield job(op=op, m=m, n=n, k=k, d=d, threads=18, impl="simd" if k > 1 else "scalar", sched="rows")


BE_SHAPES = [(2048, 2048, 1), (2048, 2048, 16), (2048, 2048, 64), (2048, 2048, 256), (2048, 2048, 2048),
             (8192, 2048, 256), (2048, 8192, 256), (8192, 8192, 64)]


def breakeven():
    for m, n, k in BE_SHAPES:
        threads = [1, 18]
        for t in threads:
            for d in [1.0]:
                yield job(op="dense", m=m, n=n, k=k, d=d, threads=t)
            for d in DENSITIES:
                yield job(op="sparse", m=m, n=n, k=k, d=d, threads=t)
    # control: dense time must not depend on the density of A
    for d in [0.001, 0.1, 0.5]:
        yield job(op="dense", m=2048, n=2048, k=256, d=d)


def wset():
    for n in [32, 64, 96, 128, 192, 256, 384, 512, 768, 1024, 1536, 2048, 3072, 4096]:
        for t in [1, 18]:
            yield job(op="dense", m=n, n=n, k=n, threads=t)
        if n <= 2048:
            yield job(op="dense", m=n, n=n, k=n, impl="scalar")
        yield job(op="blas", m=n, n=n, k=n)
    # sparse: 32 nonzeros per row, k = 64, so B grows as 256 n bytes
    for p in range(8, 20):
        n = 1 << p
        for s in ["uniform", "banded"]:
            for t in [1, 18]:
                yield job(op="sparse", m=n, n=n, k=64, d=32 / n, struct=s, threads=t)


def tiling():
    for n, d in [(2048, 0.02), (32768, 0.002)]:
        for tile in [4, 8, 16, 32, 64]:
            yield job(op="sparse", m=n, n=n, k=256, d=d, tile=tile)
        for impl in ["scalar", "colmajor"]:
            yield job(op="sparse", m=n, n=n, k=256, d=d, impl=impl)
    for kc in [32, 64, 128, 256, 512, 1024, 2048]:
        yield job(op="dense", m=2048, n=2048, k=2048, kc=kc)
    for mc in [12, 48, 96, 192, 384, 768, 2048]:
        yield job(op="dense", m=2048, n=2048, k=2048, mc=mc)
    for n in [256, 512, 1024, 2048, 4096]:
        for impl in ["scalar", "simd"]:
            yield job(op="dense", m=n, n=n, k=n, impl=impl)
            slow = dict(reps=1) if n == 4096 else {}
            yield job(op="ikj", m=n, n=n, k=n, impl=impl, **slow)
        if n <= 1024:
            yield job(op="ijk", m=n, n=n, k=n, impl="scalar")


def structure():
    n, d, k = 65536, 64 / 65536, 64
    for s in ["uniform", "banded", "block", "skewed"]:
        yield job(op="sparse", m=n, n=n, k=k, d=d, struct=s)
        for sched in ["rows", "nnz", "dynamic"]:
            yield job(op="sparse", m=n, n=n, k=k, d=d, struct=s, threads=18, sched=sched)


def conversion():
    for m, n in [(2048, 2048), (8192, 8192)]:
        for d in [0.001, 0.01, 0.05, 0.1, 0.2, 0.3, 0.5]:
            for t in [1, 18]:
                yield job(op="conv", m=m, n=n, d=d, threads=t)


def gather():
    for p in range(10, 20):
        n = 1 << p
        for impl in ["scalar", "gather"]:
            yield job(op="sparse", m=n, n=n, k=1, d=64 / n, impl=impl)


def smallthreads():
    for n in [16, 32, 64, 128, 256, 512]:
        for t in [1, 18]:
            yield job(op="dense", m=n, n=n, k=n, threads=t)
            yield job(op="sparse", m=n, n=n, k=16, d=0.05, threads=t)


def sched():
    # static (round-robin) against dynamic scheduling of dense GEMM at the same block size;
    # m = 1944 = 18 * 108, so every block size below gives each thread the same number of blocks
    for block in [108, 54, 18]:
        for s in ["rows", "dynamic"]:
            yield job(op="dense", m=1944, n=2048, k=2048, threads=18, sched=s, block=block)


EXPERIMENTS = dict(peaks=peaks, speedup=speedup, breakeven=breakeven, wset=wset, tiling=tiling,
                   structure=structure, conversion=conversion, gather=gather, smallthreads=smallthreads, sched=sched)


def main():
    quick = "--quick" in sys.argv
    names = [a for a in sys.argv[1:] if not a.startswith("--")] or list(EXPERIMENTS)
    session = ("quick_" if quick else "") + datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    outdir = os.path.join(ROOT, "data", "raw", "quick") if quick else os.path.join(ROOT, "data", "raw")
    jobdir = os.path.join(ROOT, "build", "jobs")
    os.makedirs(outdir, exist_ok=True)
    os.makedirs(jobdir, exist_ok=True)
    rounds, reps = (1, 1) if quick else (3, 3)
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
    for rnd in range(rounds):
        for name in names:
            lines = [f"exp={name} reps={reps} " + j for j in EXPERIMENTS[name]()]
            if quick:
                lines = lines[:: max(len(lines) // 6, 1)]
            random.Random(1000 * rnd + len(name)).shuffle(lines)
            path = os.path.join(jobdir, f"{name}_{rnd}.txt")
            open(path, "w").write("\n".join(lines) + "\n")
            start = time.time()
            subprocess.run([os.path.join(ROOT, "scripts", "withlock.sh"), "/usr/bin/caffeinate", "-ims",
                            os.path.join(ROOT, "build", "bench"), path,
                            os.path.join(outdir, f"{name}_{session}.csv"), str(rnd)], check=True,
                           env=dict(os.environ, VECLIB_MAXIMUM_THREADS="1"))
            note(f"round {rnd} {name}: {len(lines)} configs in {time.time() - start:.1f} s (including any lock wait) load={os.getloadavg()[0]:.2f}")
    note("end " + host())


if __name__ == "__main__":
    main()
