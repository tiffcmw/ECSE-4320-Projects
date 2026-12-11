tiling_20261211_033903.csv: the colmajor rows multiplied a different B (the row-major buffer read as column-major). Caught by the checksum comparison in analyze.py; bench.c fixed and the experiment rerun.
breakeven_ and smallthreads_20261211_033903.csv: measured with the first SpMM remainder handling (columns left after the widest tile were processed 4 at a time, so k = 16 ran with 4-wide tiles). Kernel changed, experiments rerun.

first_full_run/: the first complete set of sessions (03:39 to 03:57), replaced by one run of the final code (05:06 to 05:17).
