"""Where data goes. QUICK=1 runs write under quick/ so they never replace the
full-profile data the report is built from."""
import os

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
OUT = os.path.join(ROOT, "quick") if os.environ.get("QUICK", "0") == "1" else ROOT
RAW = os.path.join(OUT, "data", "raw")
PROCESSED = os.path.join(OUT, "data", "processed")
PLOTS = os.path.join(OUT, "plots")
BUILD = os.path.join(ROOT, "build")
OLD_RAW = os.path.join(ROOT, "data", "raw", "session_20261006")
