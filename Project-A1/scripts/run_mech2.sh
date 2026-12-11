#!/bin/bash
# Mechanism 2: QoS and process-policy experiments. Placement and clock come from per-thread
# counters in every row; the Instruments probes are an independent cross-check (need Xcode).
set -euo pipefail
cd "$(dirname "$0")"
caffeinate -dimsu bash -c 'python3 exp_qos.py && if [ "${SKIP_XCTRACE:-0}" != 1 ]; then (python3 probe_core_type.py --reps 15 default background && python3 probe_core_type.py --reps 15 --wrap "/usr/sbin/taskpolicy -b" none && python3 probe_core_type.py --reps 15 --threads 4 default background) || echo "Instruments probes skipped (needs Xcode xctrace)"; fi'
