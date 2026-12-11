#!/bin/bash
# Record the machine and toolchain.  capture_env.sh <label>
cd "$(dirname "$0")/.."
mkdir -p data/env
{
  echo "captured: $(date '+%Y-%m-%dT%H:%M:%S%z')"
  echo "model: $(sysctl -n hw.model) $(sysctl -n machdep.cpu.brand_string)"
  for k in hw.physicalcpu hw.logicalcpu hw.memsize hw.cachelinesize hw.pagesize \
           hw.perflevel0.name hw.perflevel0.physicalcpu hw.perflevel0.l1dcachesize hw.perflevel0.l2cachesize hw.perflevel0.cpusperl2 \
           hw.perflevel1.name hw.perflevel1.physicalcpu hw.perflevel1.l1dcachesize hw.perflevel1.l2cachesize hw.perflevel1.cpusperl2 \
           vm.swapusage; do echo "$k: $(sysctl -n $k)"; done
  echo "os: $(sw_vers -productName) $(sw_vers -productVersion) ($(sw_vers -buildVersion))"
  echo "kernel: $(uname -r)"
  echo "compiler: $(clang --version | head -1)"
  echo "python: $(python3 --version) numpy $(python3 -c 'import numpy;print(numpy.__version__)') matplotlib $(python3 -c 'import matplotlib;print(matplotlib.__version__)')"
  pmset -g batt | head -2
  pmset -g | grep -E 'powermode|lowpowermode'
  uptime
} > data/env/env_${1:-now}.txt
