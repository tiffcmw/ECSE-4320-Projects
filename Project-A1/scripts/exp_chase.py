"""E1a (latency vs working set) and E1b (TLB reach: packed vs one node per page)."""
import runlib
from sizes import chase_sizes

q = runlib.quick()
reps = "3" if q else "5"
rounds = 1 if q else 3

cfgs = [{"label": {"design": "random_a", "n_nodes": b // 128},
         "args": ["--bytes", str(b), "--stride", "128", "--mode", "random", "--reps", reps, "--warmups", "2"]}
        for b in chase_sizes(q)]
runlib.run_experiment("chase_random", "chase", cfgs, rounds=rounds)

# E1b: same number of cache lines, three placements. packed = contiguous lines;
# paged_regular = one node per 16 KB page at a regularly advancing in-page offset
# (the round-1 layout, stride 16512); paged_rand = one node per page at a random
# in-page offset (round 2). The two layouts give different costs; the cause is not known.
cfgs = []
for layout, stride, mode in (("packed", 128, "random"), ("paged_regular", 16512, "random"), ("paged_rand", 16384, "paged_rand")):
    for lg in range(4, 17, 2 if q else 1):
        n = 2 ** lg
        cfgs.append({"label": {"design": "tlb", "layout": layout, "n_nodes": n},
                     "args": ["--bytes", str(n * stride), "--stride", str(stride), "--mode", mode,
                              "--reps", reps, "--warmups", "2"]})
runlib.run_experiment("chase_tlb", "chase", cfgs, rounds=rounds)
