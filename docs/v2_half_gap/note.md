# INS-IMPROVE-172: the v2-half gap (design note)

Descriptive only. No verdict word. Statistics stay gated (6 cutoff clusters
< 10). Every number below is measured from `ledger/ledger.json` (main
4d663058 content) and the sweep `ensemble.json` files in the archive
checkout, by `benchmarks/decompose_v2_half.py`
(output: `decompose.txt`, `decompose.json`). Moos's and AlphaCode's figures
in the dispatch (57 rows, 49 of 57, median 0.796, POUL 2026-11-16 36.635
vs 30.446) are relayed, not reproduced by me: my row set is 55 usable day
rows over 40 unique (ticker, as_of) pairs (the loader now scores one row per pair; see the reconciliation
at the end; GOUR 2026-11-25 has no usable ewma94
sigma, POUL and NVDA 2026-11-12 have no sigma in their sweep and are loader exclusions).

## 1. Decomposition, per row

Per row: published half (ledger lo/hi), recomputed half = 1.15 x sigma x
RISK_MULT(level) x 100 (sigma = sigma60_daily else sigma_daily; level from
the sweep's risk), the sweep's own `formula` tag, its `band_calibration`
record, and whether the published centre equals the sweep's own
expected_move_pct.

| group (era, sigma key, band_calibration) | rows | published / recomputed min, median, max | centre 0 | centre = sweep expected_move_pct |
|---|---|---|---|---|
| no formula tag, sigma_daily only, band_calibration absent | 50 | 1.1135, 1.2639, 1.4153 | 0 | 50 of 50 |
| formula v2-594, sigma60_daily, band_calibration applied=false | 5 | 0.9983, 0.9999, 1.0031 | 5 | 5 of 5 |

- **The 5 v2-594 rows**: no component is left. Risk level, sigma60 and k
  = 1.15 reproduce the published half within 0.3% (rounding), and the
  sweep records the calibration layer as not applied. Gap contribution:
  none.
- **The 50 earlier rows**: their sweeps carry no formula tag, no sigma60
  and no band_calibration record, and the published centre is the sweep's
  own expected_move_pct on 50 of 50 (not 0). These bands were produced
  before the v2-594 freeze, by a formula whose code is not in the repo
  history I can reach (history starts at the 2026-11-26 merge; searches for
  earlier versions of the band lines return nothing). What I can measure:
  - risk level shows as steps in published half / (sigma_daily x 100)
    (medians: none 1.370, elevated 1.773, unknown 1.875, shock 2.194), so a
    level multiplier is in the published band;
  - the smallest published/recomputed ratio, 1.1135, equals 1.2816 / 1.15
    (1.1144) to 0.1%, i.e. a z of 1.2816 where v2 uses k = 1.15;
  - the rest (up to a further factor of about 1.27 over a 1.2816 x sigma x
    level base) is not explained: a disagreement-widening reconstruction
    with today's family weights fits within 3% on 4 of the 49 rows it was
    tried on only (the POUL.CA 2026-11-25 row was added later, 991u), so I
    do not claim it.
  - k rescale (b recentre and k from the #593 layer): not identified for
    these rows. The sweeps record no calibration and the centre equals the
    sweep's expected move, so the evidence does not show the #593 layer
    acting. Whether an earlier code version applied it is unverified.

**Correction to my 168c report**: I attributed the 48 non-zero-centre rows
to the #593 recentre/rescale from reading `scripts/ensemble.py`
L1543-1553. The row evidence above does not support that for these rows:
the 4 rows that came from v2-594 sweeps match with the layer unapplied, and
the 49 others come from sweeps that predate the v2-594 formula. The dispatch
repeats the #593 cause; for the 49 rows I cannot confirm it.

## 2. Decision: published half as the ledger arm's v2 column?

The decision is Moos's; this is the evidence and my lean.

- What each column is. Recomputed = the frozen v2 band (centre 0,
  k 1.15) applied to every row, i.e. the pre-registered comparator. It is
  the counterfactual for 50 of 55 rows. Published = the band that was
  actually shown for those rows; on 50 of 55 it comes from an earlier
  formula, so it is a mix of formulas by sweep date, and equals the frozen
  v2 only on the 5 v2-594 rows.
- Effect on the ewma94 read (991c c-5, updated for the registered naive baseline of 991b). In the
  ledger arm `load_ledger_rows` builds `naive_half` from the registered baseline: V2_NAIVE_K x the
  sweep's sigma (sigma60_daily, else sigma_daily) x the session count x 100, centred at zero. It does
  NOT derive the baseline from the published endpoints. The challenger, the recomputed v2 and the
  naive baseline are all scored on the same rows, and the published lo/hi is carried only as a
  reference column (`is_pub` / `in_pub`). So making the v2 column the published half would NOT make
  it equal the naive band, and its RangeSkill against that baseline would not be zero by
  construction (the earlier version of this note said so under the old, published-derived baseline;
  that claim is withdrawn). The challenger's RangeSkill is measured against the registered naive
  baseline, not against the published band, so it does not directly measure skill against what was
  shown. Using the published half as the v2 column would still drop the frozen-v2 comparator the keep
  rule is written against. The +0.0341 figure is Moos's (relayed, not run by me; the ledger arm
  prints no statistics at 6 clusters), so I state no new effect size.
- My lean (a design choice, mine, unchanged in direction, reasons updated to the current baseline
  contract): keep the 168d design. Recomputed v2 stays the comparator column; the published lo/hi
  stays as the reference column. The reason is the keep rule's comparator, not a zero-by-construction
  result. No new implementation is needed, so none is on this branch. If Moos picks "published half"
  anyway, the change is small (swap which half feeds `is_v2` / `in_v2` in `score_rows`), it changes the
  meaning of the keep rule, and it needs a fresh pre-registration note.

## 3. Open items

- The pre-v2-594 band code is not in reachable history, so the extra
  widening on the 49 earlier rows is unexplained. Someone with the earlier
  ensemble.py (or its sweep-time source) can close it.
- Era split going forward: new rows come from v2-594 sweeps, where the
  gap is 0 so far on 5 rows; the gap will shrink as those accumulate.

## Row count reconciliation: 55, 52, 38 and 39 (restated for the one-row-per-(ticker, as_of) loader, 991o F6)

Two different row sets are in this directory and they must not be mixed:

- **`decompose.json` / `decompose.txt` are per ledger row, not deduplicated.** `decompose_v2_half.py`
  keeps every matured day row with a usable sigma: **55 rows over 40 unique (ticker, as_of) pairs**
  (15 repeated rows: POUL.CA 3x on 2026-11-13, 9x on 11-16, 4x on 11-18, 2x on 11-19, 2x on 11-25; 15 = 55 - 40). Its 2
  exclusions are POUL.CA and NVDA 2026-11-12 (no sigma in the sweep ensemble). The group counts in section 1
  (50 and 5) are over these 55 rows, so they count reruns of the same pair more than once.
- **`ledger_sigma_measure/measure.json` / `measure.txt` follow the loader, which now keeps one row per
  (ticker, as_of)** (991n F5: the lexicographically greatest sweep path wins, each other row is excluded
  with a "duplicate" reason). The file used to hold 52 rows over only 38 unique pairs, so it could not be
  reproduced by the current loader, which removes those same 14 rows. It now holds **38 rows (38 unique
  pairs)** and **16 exclusions**: 2 loader sigma exclusions (POUL.CA and NVDA 2026-11-12) and the 14
  duplicates, each listed with the sweep kept. In every one of the 4 repeated pairs the kept row is the
  greatest sweep path and all repeated rows were scorable, so the 38 rows are exactly the 52 minus the 14
  lesser-sweep rows (the "scorable first" rule of 991o F3 changes none of them). Summary now: all rows
  rel diff mean 0.1779, median 0.1930; centre 0: 4 rows; centre non-zero: 34 rows (was 48); RISK_MULT counts
  {1.0: 5, 1.2: 8, 1.3: 12, 1.5: 13}.
- **How these were produced.** The archive checkout is not part of this repository and was not available
  when this was restated. The measure files were rebuilt from the rows already in the committed
  `measure.json`, with the loader's own duplicate rule (greatest sweep path, in ledger order) and
  `measure_ledger_sigma.stats`; no sweep was re-read. Re-running `measure_ledger_sigma.py` against the
  archive should give the same 38 rows and 16 exclusions.
- **The re-run was done (991q, recorded in `docs/ledger_sigma_measure/PROVENANCE.txt`).** `measure.json` and
  `measure.txt` were regenerated with `measure_ledger_sigma.py` against `origin/archive` (git HEAD
  549a31b1fb9f6813f1336bba0b7191c3224de729) and now hold **39 measurements and 18 exclusions** (previous
  snapshot: 38 and 16, from an older archive). The 18 include GOUR.CA 2026-11-25 (no usable ewma94 sigma,
  fewer than 25 returns). The 38 rows and 16 exclusions stated above are the earlier, superseded figures; the
  measure files were changed by the re-run, and the rerun counts are the current ones.

How the counts fit together (all from files in this checkout):

- `ledger/ledger.json` at this commit has 57 matured, non-dividend-gap day rows over 42 unique
  (ticker, as_of) pairs.
- 39 measurements are in the regenerated `measure.json` (991q re-run; earlier snapshot 38). 40 pairs are decomposed. GOUR.CA 2026-11-25 has
  a v2 sigma but no usable ewma94 sigma (fewer than 25 returns), so `score_rows` drops it and the ledger
  arm scored **38 pairs** on the earlier archive, not 52 (re-check against the 39 measurements before quoting). The earlier "52 scored pairs" counted reruns of the same pair separately.
- POUL.CA and NVDA 2026-11-12 are the 2 loader exclusions (no positive finite sigma60 in the sweep ensemble).
- The 3 pairs that are not measured are those two and GOUR.CA 2026-11-25. POUL.CA 2026-11-25 **is**
  measured: `measure.json` carries its sweep 214314 row (sweep 063413 is the loader's duplicate exclusion),
  and `decompose.json` now carries both sweeps' rows (991u; the earlier omission was an artefact of the
  archive checkout available at the time). No pair's status is left unstated.
- The earlier wording that `score_rows` dropped POUL and NVDA as "no usable v2 sigma" described the loader
  before 991b and stays withdrawn. The earlier line "No other row differs" is replaced by the list above.
