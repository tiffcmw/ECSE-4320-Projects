"""E1c: bandwidth vs working set, sequential vs pseudo-random line order, plus triad (single thread)."""
import runlib
from sizes import bw_sizes

q = runlib.quick()
reps = "3" if q else "5"
cfgs = [{"label": {"kernel_cfg": k}, "args": ["--kernel", k, "--bytes", str(b), "--reps", reps]}
        for b in bw_sizes(q) for k in ("read_seq", "read_rand", "triad")]
runlib.run_experiment("bw", "bw", cfgs, rounds=1 if q else 3)
