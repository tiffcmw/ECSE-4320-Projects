#!/usr/bin/env python3
"""Correctness runs: stress test (plain, AddressSanitizer+UBSan, ThreadSanitizer) and the two
injected-bug builds. Writes logs to data/env/ and one row per bug run to data/raw/bugs.csv.
Run under scripts/withlock.sh after scripts/build.sh all."""
import csv
import os
import re
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV = os.path.join(ROOT, "data", "env")
BUG_RUNS = 20


def run(binary, args, extra=None, timeout=600):
    env = dict(os.environ, **(extra or {}))
    try:
        p = subprocess.run([os.path.join(ROOT, "build", binary), *map(str, args)], capture_output=True, text=True,
                           env=env, timeout=timeout, errors="replace")
        return p.returncode, p.stdout + p.stderr
    except subprocess.TimeoutExpired:
        return "timeout", ""


def main():
    os.makedirs(ENV, exist_ok=True)
    os.makedirs(os.path.join(ROOT, "data", "raw"), exist_ok=True)
    ok = True
    for name, binary, args in (("stress", "stress", (10, 40000)), ("stress_asan", "stress_asan", (3, 20000)),
                               ("stress_tsan", "stress_tsan", (3, 10000))):
        rc, out = run(binary, args)
        warnings = len(re.findall(r"WARNING: ThreadSanitizer|ERROR: AddressSanitizer|runtime error", out))
        with open(os.path.join(ENV, name + ".log"), "w") as f:
            f.write(f"$ {binary} {args[0]} {args[1]}\nexit {rc}, sanitizer reports {warnings}\n{out}")
        print(name, "exit", rc, "reports", warnings, out.strip().splitlines()[-2:])
        ok = ok and rc == 0 and warnings == 0
    rows = []
    for bug in ("stale_bucket", "size_race"):
        rc, out = run(f"bug_{bug}_tsan", (1, 3000), {"TSAN_OPTIONS": "halt_on_error=1"})
        found = "WARNING: ThreadSanitizer: data race" in out
        with open(os.path.join(ENV, f"bug_{bug}_tsan.log"), "w") as f:
            f.write(f"exit {rc}\n" + "\n".join(out.splitlines()[:40]) + "\n")
        rows.append(dict(bug=bug, build="tsan", run=0, outcome="race reported" if found else "nothing", failed_checks=""))
        for i in range(BUG_RUNS):
            rc, out = run(f"bug_{bug}", (1, 20000), timeout=60)
            m = re.search(r"(\d+) failures", out)
            outcome = "passed" if rc == 0 else "failed checks" if rc == 1 else "crashed" if rc != "timeout" else "hung"
            rows.append(dict(bug=bug, build="plain", run=i + 1, outcome=outcome, failed_checks=m.group(1) if m else ""))
        got = [r["outcome"] for r in rows if r["bug"] == bug and r["build"] == "plain"]
        print(bug, "tsan:", found, "plain:", {o: got.count(o) for o in set(got)})
    with open(os.path.join(ROOT, "data", "raw", "bugs.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["bug", "build", "run", "outcome", "failed_checks"], lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    if not ok:
        raise SystemExit("a correctness run failed")


if __name__ == "__main__":
    main()
