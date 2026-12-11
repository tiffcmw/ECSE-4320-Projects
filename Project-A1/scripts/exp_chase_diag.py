"""AI-resilience diagnosis: sequential chain over a 1 GB buffer at increasing node
spacing. Larger spacing means fewer nodes and fewer lines, so each spacing also
runs a random single-cycle chain over exactly the same nodes (H9)."""
import runlib

q = runlib.quick()
B = str(1 << 30)
cfgs = []
for stride in (128, 256, 512, 1024, 2048, 4096, 16384, 65536):
    for design in ("seq", "random"):
        cfgs.append({"label": {"design": design, "stride": stride},
                     "args": ["--bytes", B, "--stride", str(stride), "--mode", design, "--reps", "5", "--warmups", "2"]})
runlib.run_experiment("chase_diag", "chase", cfgs, rounds=1 if q else 3)
