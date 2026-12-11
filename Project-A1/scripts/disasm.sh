#!/bin/bash
# Record the machine code of the timed hot loops (chase and sequential read kernel).
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p data/diagnostics
python3 - <<'PY'
import re, subprocess
lines = subprocess.run(["otool", "-tvV", "build/chase"], capture_output=True, text=True, check=True).stdout.splitlines()
out = ["# otool -tvV build/chase: the 'ldr xN, [xN]; subs; b.ne' loops (destination = base register, so each load depends on the last).",
       "# The same code runs for the random and the sequential layout; they differ only in the data."]
for i, l in enumerate(lines):
    if re.search(r"\bldr\s+(x\d+), \[\1\]", l) and "subs" in lines[i + 1] and "b.ne" in lines[i + 2]:
        out += lines[max(0, i - 2):i + 3] + ["--"]
if len(out) < 4:
    raise SystemExit("dependent-load loop not found")
open("data/diagnostics/chase_loop_disassembly.txt", "w").write("\n".join(out) + "\n")
PY
{
  echo "# otool -tvV build/bw: _read_seq (eight ldp q pairs and eight eor3 per 256 B)."
  otool -tvV build/bw | awk '/^_read_seq:/{f=1} /^_read_rand:/{f=0} f'
} > data/diagnostics/read_seq_disassembly.txt
