# QRF centre scoring, cells 91-102 (INS-IMPROVE-179)

The one scoring registered in docs/round175_qrf_design_prereg.md. Descriptive: counts first, no verdict.
**Provenance of the committed outputs (986d P2).** `score_cells_91_102.txt` / `.json` were committed in af096a734 (179) and were produced by the scripts at that revision. They predate two later changes: the 986a scorer changes in 29b70e64f, and the 986c change in 06555b0 that corrected the r21 feature (the mean trailing-21 count) and separated rebuild notes from exclusions in the centre scorer. So the committed centre scores come from the earlier model, with the stored pre-correction q50 centres, and their `excluded` field predates the rebuild-note separation. The scored-once experiment was NOT rerun, and these files were not regenerated. Running the command below at the current head would give different centres; the committed files are the one registered scoring as it was run.

`score_cells_91_102.txt` / `.json` are the output of (at revision af096a734)

    python3 scripts/score_qrf_centre_91plus.py --captures <12 capture dirs, cells 91-102, from the archive branch> \
      --store /tmp/arch/ohlcv/yahoo --harvest docs/disclosure_harvest/full/ann2 \
      --decisions evaluation/macro_series/cbe_decisions.json \
      --cpi evaluation/macro_series/cpi_annual_urban_headline.csv --json OUT --cache CACHE

(two resumed invocations, the run hit the tool time limit twice; the cache holds the deterministic per-cutoff,
per-horizon predictions, so the output equals one uninterrupted run). 2 cutoff clusters per horizon, under the
keep rule's 10-cluster bar, so nothing here is a keep decision.
Design choices made in the script are listed in its docstring. The harvest holds a GOUR.CA file with no price
file in the store, so GOUR is not in the training pool (listed in the output). FAIT and FAITA share one disclosure
stream and both enter training.

v2 half-width source: the frozen v2 half-width on every row is computed from the stored `v2_sigma` of the capture (a row with a missing or zero `v2_sigma` is dropped and listed), not from a re-derived sigma60. The size of this choice versus main's adoption scorer is about 0.0003 RangeSkill (Moos's figure, relayed, not re-measured in this PR).


## STALE after 1005i i-2 (r21 denominator)

The files in this directory were produced with the earlier r21 denominator (21 x the mean daily count over the preceding 250 sessions). The registration (docs/round175_qrf_design_prereg.md, line 20) defines it as the ticker's mean 21-session count over the preceding 250 sessions, and the code now computes that (`qrf_centre.mean_21_session_count`, also used by `score_qrf_centre_91plus.dense_features`). The two differ whenever daily counts are not uniform. These artefacts are NOT regenerated in this change and are marked stale: do not read their numbers as results of the current code. Regeneration needs the harvest and capture inputs and a dated amendment decision, and is not part of this commit.
