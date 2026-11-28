# INS-IMPROVE-172: the v2-half gap (design note)

Descriptive only. No verdict word. Statistics stay gated (6 cutoff clusters
< 10). Every number below is measured from `ledger/ledger.json` (main
4d663058 content) and the sweep `ensemble.json` files in the archive
checkout, by `benchmarks/decompose_v2_half.py`
(output: `decompose.txt`, `decompose.json`). Moos's and AlphaCode's figures
in the dispatch (57 rows, 49 of 57, median 0.796, POUL 2026-11-16 36.635
vs 30.446) are relayed, not reproduced by me: my row set is 53 usable day
rows (52 scored by the 168 loader; GOUR 2026-11-25 has no usable ewma94
sigma, POUL and NVDA 2026-11-12 have no sigma in their sweep).

## 1. Decomposition, per row

Per row: published half (ledger lo/hi), recomputed half = 1.15 x sigma x
RISK_MULT(level) x 100 (sigma = sigma60_daily else sigma_daily; level from
the sweep's risk), the sweep's own `formula` tag, its `band_calibration`
record, and whether the published centre equals the sweep's own
expected_move_pct.

| group (era, sigma key, band_calibration) | rows | published / recomputed min, median, max | centre 0 | centre = sweep expected_move_pct |
|---|---|---|---|---|
| no formula tag, sigma_daily only, band_calibration absent | 49 | 1.1135, 1.2643, 1.4153 | 0 | 49 of 49 |
| formula v2-594, sigma60_daily, band_calibration applied=false | 4 | 0.9983, 0.9998, 1.0031 | 4 | 4 of 4 |

- **The 4 v2-594 rows**: no component is left. Risk level, sigma60 and k
  = 1.15 reproduce the published half within 0.3% (rounding), and the
  sweep records the calibration layer as not applied. Gap contribution:
  none.
- **The 49 earlier rows**: their sweeps carry no formula tag, no sigma60
  and no band_calibration record, and the published centre is the sweep's
  own expected_move_pct on 49 of 49 (not 0). These bands were produced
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
    with today's family weights fits within 3% on 4 of 49 rows only, so I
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
  the counterfactual for 49 of 53 rows. Published = the band that was
  actually shown for those rows; on 49 of 53 it comes from an earlier
  formula, so it is a mix of formulas by sweep date, and equals the frozen
  v2 only on the 4 v2-594 rows.
- Effect on the ewma94 read. In the ledger arm the scorer's RangeSkill is
  measured against a naive band that is already the published lo/hi
  half-width (`naive_half`). The challenger and the recomputed v2 are
  both scored against that same published band, on the same rows. Making
  the v2 column the published half would make that column equal the naive
  band (RangeSkill 0 apart from the centre offset, by construction) and
  would drop the frozen-v2 comparator the keep rule is written against. The
  challenger's read against the published band is already what its
  RangeSkill is. The +0.0341 figure is Moos's (relayed, not run by me; the
  ledger arm prints no statistics at 6 clusters), so I state no new
  effect size.
- My lean (a design choice, mine): keep the 168d design. Recomputed v2
  stays the comparator column; the published lo/hi stays as the reference
  line. No new implementation is needed, so none is on this branch. If
  Moos picks "published half" anyway, the change is small (swap which half
  feeds `is_v2` / `in_v2` in `score_rows`) but it changes the meaning of
  the keep rule and needs a fresh pre-registration note.

## 3. Open items

- The pre-v2-594 band code is not in reachable history, so the extra
  widening on the 49 earlier rows is unexplained. Someone with the earlier
  ensemble.py (or its sweep-time source) can close it.
- Era split going forward: new rows come from v2-594 sweeps, where the
  gap is 0 so far on 4 rows; the gap will shrink as those accumulate.

## Row count reconciliation: 53 vs 52 (measured, per Moos's request)

Measured by running `load_ledger_rows('ledger/ledger.json', archive)` then
`score_rows` from `benchmarks/replay_ewma94_day.py` on the same ledger and
archive checkout the decomposition used:

- The 168 loader returns 55 matured, non-dividend-gap day rows, 0 excluded
  at load.
- `score_rows` then drops 3 and scores **52 pairs**: POUL.CA 2026-11-12 and
  NVDA 2026-11-12 ("no usable v2 sigma"), GOUR.CA 2026-11-25 ("no usable
  ewma94 sigma (fewer than 25 returns)").
- The decomposition (`decompose_v2_half.py`) needs only a v2 sigma, never
  the ewma94 sigma, so it drops only POUL and NVDA: **53 usable day rows**
  (the 55 minus 2, matching `decompose.txt` "usable 53, excluded 2").
- Difference of one row = GOUR.CA 2026-11-25, present in the 53 (it is in
  `decompose.json` rows) and absent from the 52 (no ewma94 sigma). No other
  row differs: both sets are subsets of the same 55.
