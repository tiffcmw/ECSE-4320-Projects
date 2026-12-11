#!/bin/bash
# Reproduce everything from a clean build: tests, all experiments, processed data, plots.
#   ./scripts/run_all.sh            full profile (writes data/ and plots/)
#   QUICK=1 ./scripts/run_all.sh    reduced sweeps, same code paths (writes quick/, git-ignored)
# Needs AC power with Low Power Mode off (checked); keep the lid open and the machine idle.
set -euo pipefail
cd "$(dirname "$0")/.."
rm -rf build
./scripts/build.sh
./build/test_harness
./scripts/disasm.sh
python3 scripts/capture_env.py before
./scripts/run_noise.sh
./scripts/run_mech1.sh
./scripts/run_mech2.sh
./scripts/run_interaction.sh
(cd scripts && caffeinate -dimsu python3 exp_chase_diag.py)
python3 scripts/capture_env.py after
./scripts/make_plots.sh
echo "done"
