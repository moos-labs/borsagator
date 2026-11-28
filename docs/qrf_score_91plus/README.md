# QRF centre scoring, cells 91-102 (INS-IMPROVE-179)

The one scoring registered in docs/round175_qrf_design_prereg.md. Descriptive: counts first, no verdict.
`score_cells_91_102.txt` / `.json` are the output of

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
