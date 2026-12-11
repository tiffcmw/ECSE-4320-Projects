#!/bin/bash
# Build, test, measure, analyze, plot and build the report.
#   run_all.sh               everything (about 15 minutes of measurement)
#   run_all.sh --no-measure  regenerate processed data, plots and report from the saved raw data
# Builds, tests and benchmarks hold the machine-wide lock (scripts/withlock.sh).
set -euo pipefail
cd "$(dirname "$0")/.."
if [ "${1:-}" != --no-measure ]; then
  scripts/withlock.sh scripts/build.sh san
  mkdir -p data/env
  scripts/withlock.sh bash -c 'build/test_kernels | tee data/env/test_kernels.log'
  scripts/withlock.sh build/test_asan
  scripts/withlock.sh build/test_tsan
  scripts/capture_env.sh before
  python3 scripts/run_exp.py
  scripts/capture_env.sh after
fi
python3 scripts/analyze.py
python3 scripts/plot.py
python3 scripts/build_report.py
python3 scripts/make_pdf.py
# The Word copy needs python-docx; set DOCX_PYTHON to an interpreter that has it.
DOCX_PYTHON=${DOCX_PYTHON:-python3}
if "$DOCX_PYTHON" -c 'import docx' 2>/dev/null; then
  "$DOCX_PYTHON" scripts/make_docx.py
else
  echo "NOTE: python-docx not found; report/ProjectA2_Report.docx was NOT rebuilt" >&2
fi
