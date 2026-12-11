"""Interaction: scheduling placement x working-set size (round 2 design, docs/HYPOTHESES.md H7).

Conditions (placement is checked per repetition with per-level cycle counts):
  S  plain thread                         intended: Super core, full clock
  U  thread QoS utility, nothing else     control for the QoS class used in H
  H  thread QoS utility + 6 interactive spinner threads in another process
     occupying the Super cores            intended: Performance core, full clock
  B  taskpolicy -c background             intended: Performance core, low-power policy
18T: eighteen plain threads, one buffer each (supplementary)."""
import runlib
from sizes import bw_sizes, chase_sizes

q = runlib.quick()
SPINNERS = ["--kind", "compute", "--threads", "6", "--qos", "interactive", "--reps", "100000", "--warmups", "0"]
COND = {"S": {}, "U": {"qos": "utility"}, "H": {"qos": "utility", "hog": SPINNERS},
        "B": {"wrap": ["/usr/sbin/taskpolicy", "-c", "background"]}}
reps, rounds = ("3", 1) if q else ("5", 3)


def cfg(cond, label, args):
    c = COND[cond]
    out = {"label": dict(cond=cond, **label), "wrap": c.get("wrap", []),
           "args": args + (["--qos", c["qos"]] if "qos" in c else [])}
    if "hog" in c:
        out["hog"] = c["hog"]
    return out


cfgs = [cfg(c, {}, ["--bytes", str(b), "--stride", "128", "--mode", "random", "--steps", str(1 << 21),
                    "--reps", reps, "--warmups", "2"])
        for b in chase_sizes(q) for c in COND]
runlib.run_experiment("inter_latency", "chase", cfgs, rounds=rounds)

cfgs = [cfg(c, {"kernel_cfg": k}, ["--kernel", k, "--bytes", str(b), "--reps", reps])
        for b in bw_sizes(q) for c in ("S", "H", "B") for k in ("read_seq", "read_rand")]
runlib.run_experiment("inter_bw", "bw", cfgs, rounds=rounds)

cfgs = [{"label": {"cond": "18T", "bytes": b},
         "args": ["--kind", "mem", "--threads", "18", "--qos", "none", "--bytes", str(b), "--chunks", "100",
                  "--chunk_steps", "20000", "--reps", reps, "--warmups", "1"]}
        for b in chase_sizes(q) if b <= 256 << 20]
runlib.run_experiment("inter_18t", "qos_loop", cfgs, rounds=rounds)
