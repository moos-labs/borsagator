# INS-IMPROVE-175: QRF experiment on disclosure counts + macro features, design and pre-registration

Written and committed BEFORE any feature is built or any score is computed. Design only: no model is fitted, no row is scored, no verdict word, no ensemble.py or frozen-value edits. Source: Moos Slack dispatch INS-IMPROVE-175 (thread ts 1795888910.708479, read by the agent via Slack search). Not a keep, not an adoption.

## 1. The 14:30 boundary (settled first)
- Evidence: ETEL, Mubasher stamp 06-Apr-2026 14:30 (a Monday), EGX NewsDetails date 07/04/2026 (docs/timestamp_check/results.json on branch ins/improve-174-timestamp-check, item id 4125915 / EGX 286068). One item, so the evidence is thin. It is the only exact-14:30 item among the 20 checked.
- Rule chosen: `>= 14:30` belongs to the next trading day (Sun-Thu). `scripts/disclosure_counts.py` previously used strictly `> 14:30`; it is aligned to `>= 14:30` in this branch (module doc, `session_date`, `scripts/test_disclosure_counts.py`).
- Effect on the committed harvest (measured by re-running scripts/session_count_table.py on docs/disclosure_harvest/full/ann2): 7 items carry an exact 14:30 stamp; `session_counts.tsv` and `session_summary.tsv` are regenerated here and the diff is limited to those items' sessions.
- Still a rule, not a verified fact: n = 1 at the boundary. It stays "pending Moos's confirmation" with the 174 tally (pre-close 10/10, after-close 6 of 10).

## 2. Holiday handling (design choice, mine)
Options: (A) a sourced holiday list that skips closed sessions; (B) tolerate a one-session shift. The only observed miss is JUFO 25-Jun-2025 (Hijri New Year, Thu 26 Jun closed, next session Sun 29/06; relayed from the dispatch, not verified by me beyond the 174 row).
- Chosen: B for the first experiment. No holiday list exists in the repo with sourced rows, and a list built from memory would break the "every value carries a source" rule. Day-level counts are never a feature. Features use trailing windows of 5 and 21 sessions (section 3), where a one-session shift moves every item stamped on the affected session across a window edge: the displacement is one SESSION, and the number of items it moves is the item count of that session, which is NOT bounded by one (two disclosures that share the session move together). No measured per-session item-count bound is claimed here. Option B is unchanged (1006j j-5).
- A is the follow-up: if a sourced EGX closure list is added (date, source_url, source_name per row), the rule skips those dates and the features are rebuilt before scoring. Switching A/B after scoring is not allowed.
- The count of items that fall within one session of a CBE decision date or a listed closure is printed, not used to drop rows.

## 3. Pre-registered features (fixed before fitting; point in time at the cutoff)
Disclosure counts (session-date rule above, ticker-level, items sharing an id count once):
- d5 = items in the last 5 sessions up to and including the cutoff session; d21 = last 21 sessions.
- r21 = d21 divided by the ticker's own mean 21-session count over the preceding 250 sessions (undefined if fewer than 250 sessions of history; the row is then dropped from the QRF and listed).
Macro (only series already collected in evaluation/macro_series, each with published_date <= cutoff):
- policy regime (tightening / easing / hold) from the last CBE decision at or before the cutoff, decision date counted from the next session;
- sessions since the last CBE decision;
- latest published CPI YoY (urban headline) and its change versus the value 3 releases earlier. Months with no CPI row are missing, not filled; the QRF treats missing as a separate level and the rows are counted.
Not used: FX, T-bill, volume, volatility, technicals, sentiment, dividend or results calendars, index regime (closed or uncollected routes).
Disclosure data start 2022-01-01, so every feature row starts after that and after 250 sessions of history.

## 4. Horizons and target
Day, week, month = 1, 5, 21 sessions (ledger.DEFAULT_SESSIONS). Target: realised move percent of the cell's buy-and-hold row, as in the #436 scorer. Dividend-gap rows are excluded as in earlier rounds. 1006b-6 scope clarification (my reading of this section and section 5, flagged for review): this exclusion applies to the SCORED rows, the cell buy-and-hold rows the ledger scores. It is not applied to the dense training pool in section 5, whose rows are built from the price series alone; section 5 defines them with no dividend exclusion and the harness holds no ex-date data for them. Applying the ledger dividend-gap definition to training would be a design change and needs ex-date data, so it is not done here.

## 5. Model and the object that is scored
- Quantile regression forest (stdlib only is a harness rule; the forest itself would need a library, so the fit is a separate dispatch and this document does not choose the package or the seed policy beyond: seed 20261125, 5000 bootstrap reps for the CI).
- The QRF is an input to the CENTRE only: its predicted median replaces the frozen v2 centre; the half-width stays frozen v2's. Reason (mine): width, volatility and conformal routes are closed, so a width-bearing QRF would reopen them. The 10/90 quantile width arm is not part of this experiment.
- Training rows: dense ticker-session rows from the long-history price series, each with features at its own cutoff and a realised target that finished before the scored cutoff (expanding walk-forward, no row whose window overlaps the scored cutoff's forecast window).
- Comparison: frozen v2 on the same rows.

## 6. Scope and data discipline
- Seen cells 1-90: no scoring of the QRF on them. They may be read only for descriptive counts of feature coverage (rows with a usable feature set, per cell, no returns).
- Scored once: cells 91-102 (12 cells, 2 cutoffs, 2025-08-15 and 2025-11-14, per docs/round72_macro_event_design.md section 5) plus the forward ledger as captures mature.
- 91+ rows are not loaded until a dispatch explicitly runs the scoring.
- Cluster unit: cutoff date.

## 7. Keep rule (loop bar, fixed before any number)
KEEP only if, on every horizon, on untouched rows: (a) RangeSkill of the QRF-centre candidate versus frozen v2 on the same rows has a cutoff-clustered 95 percent CI lower bound above 0; (b) the cutoff-clustered coverage CI overlaps [0.75, 0.85] with width at most 0.15; (c) at least 10 cutoff clusters back the horizon, at least 30 rows and 5 tickers. Fewer than 10 clusters is reported as a count, never a pass or fail. One scoring. No KEEP is an adoption by itself.

## 8. Known limits
- 91+ holds 2 cutoffs, so (c) cannot be met on it. KEEP depends on forward-ledger clusters. A forward ledger of 13 cutoff dates per horizon with one policy regime (round 79) means regime features have no variation there.
- The ticker coverage of the harvest is 34 tickers; the six backtest names are covered only if they are among them (the coverage count per name is the first printed output of the build, not asserted here).
- Boundary rule rests on one item; holiday handling is a tolerance, not a calendar.
- Descriptive build prints counts only; no score and no verdict word.
