"""Record hardware, OS, tool versions, build flags and power state to data/env/."""
import os
import re
import subprocess
import sys
from datetime import datetime

from paths import OUT, ROOT

CMDS = [
    "sw_vers", "uname -srm",
    "sysctl hw.model machdep.cpu.brand_string hw.physicalcpu hw.logicalcpu hw.memsize hw.pagesize hw.cachelinesize hw.tbfrequency",
    "sysctl hw.nperflevels hw.perflevel0 hw.perflevel1",
    "ioreg -l -p IODeviceTree | grep -E '\"cluster-type\"|\"logical-cpu-id\"'",
    "clang --version", "python3 --version",
    "python3 -c 'import numpy, matplotlib; print(\"numpy\", numpy.__version__, \"matplotlib\", matplotlib.__version__)'",
    "pmset -g batt", "pmset -g | grep -E 'powermode|lowpowermode'", "pmset -g therm", "uptime",
    "ps -Ao pcpu,comm -r | head -8 | sed -E 's#/.*/##'",
]


def main():
    os.makedirs(os.path.join(OUT, "data", "env"), exist_ok=True)
    tag = sys.argv[1] if len(sys.argv) > 1 else "run"
    path = os.path.join(OUT, "data", "env", f"env_{datetime.now():%Y%m%d_%H%M%S}_{tag}.txt")
    with open(path, "w") as f:
        f.write(f"captured {datetime.now().astimezone().isoformat(timespec='seconds')}\n")
        flags = re.search(r'^CFLAGS="(.*)"', open(os.path.join(ROOT, "scripts", "build.sh")).read(), re.M).group(1)
        f.write(f"build flags: {flags}\n")
        for c in CMDS:
            out = subprocess.run(c, shell=True, capture_output=True, text=True).stdout
            f.write(f"\n$ {c}\n{out}")
    print("wrote", path)


if __name__ == "__main__":
    main()
