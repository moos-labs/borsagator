# ewma94 day sensitivity on the 166 screen data (INS-IMPROVE-167 a), descriptive only

`python3 benchmarks/sensitivity_ewma94_day.py --history <staged dir> --json ewma94_day_sensitivity.json` (1000 cluster-bootstrap reps, seed 20261125; the 166 screen used 2000, so CI and p differ slightly in the last digit).
Data and pair construction: benchmarks/screen_band_models.py unchanged, staged Open = previous close (only gk60 uses Open, not ewma94). Output: ewma94_day_sensitivity.txt/.json.
