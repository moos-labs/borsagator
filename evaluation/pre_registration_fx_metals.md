# FX and metals expansion (#972 phase 1): pre-registration

Written and committed BEFORE any scoring. This document scores nothing and contains no result. Spec: Moos Slack thread 1795858029.067639, message 1795865381.336299 (read in full by the author). Plan source: INS-FXMETALS-PLAN, Slack 1795857972.733689 and addendum 1795858167.876569 (read). Branch improve-151-fx-metals-harvest, harvest head 4322a624.

Items marked DESIGN CHOICE are the author's, for Moos's review. Anything not fixed by the spec or plan is marked OPEN and is not guessed.

## 1. Verified universe
FX, 13 series (Yahoo chart API, plan 1795857972.733689 section 1; author re-fetched all five not yet harvested on 2026-11-28, daily bars from 2019-01-01):
- Majors and crosses: EURUSD=X, GBPUSD=X, USDJPY=X, USDCHF=X, AUDUSD=X, USDCAD=X, EURGBP=X, EURJPY=X.
- EGP: EGP=X (USD/EGP), EUREGP=X, GBPEGP=X.
- Pegged controls: USDSAR=X, USDAED=X.
Derived, never fetched: SAR/EGP = USDEGP / USDSAR; AED/EGP = USDEGP / USDAED.
Not used (not found on Yahoo): XAUUSD=X, XAGUSD=X, XPTUSD=X, XPDUSD=X, SAREGP=X, AEDEGP=X. Frankfurter XAU/XAG removed.
Metals: GC=F and SI=F only, labelled "futures research proxy, not tradeable spot" in every table, file and chart. Platinum and palladium futures are out of phase 1.
Harvest gap (caveat): scripts/fetch_fx_metals_store.py at 4322a624 harvests 8 FX symbols (EGP=X, EUREGP=X, EURUSD=X, GBPUSD=X, JPY=X, CHF=X, AUDUSD=X, CAD=X). EURGBP, EURJPY, GBPEGP, USDSAR and USDAED are verified live but not yet in the harvest. Adding them is a separate build; no scoring uses them until harvested and hashed.

Derived files (built by the harvest script, labelled DERIVED-cross-rate-not-fetched, never fetched): SAREGP_DERIVED.csv = USDEGP close / USDSAR close; AEDEGP_DERIVED.csv = USDEGP close / USDAED close. Common-date rule: a date is kept only when both series have a positive close on the same session date; other dates are dropped and counted. Close only (a ratio's high/low cannot be built from two series' highs and lows, so those columns are empty and range scoring does not apply to these files). Inputs keep the harvest session dates unchanged; the section 2 session rules apply when scoring. The 2024-03-06 exclusion (section 3) applies to these files too.

## 2. Session rule
- Session = one UTC day of the API bar. A Sunday bar merges into the following Monday (Sunday open to Monday close; high and low over both).
- The Friday-close to Monday-open gap belongs to Monday's range.
- Day = next session, week = 5 sessions, month = 21 sessions.
- Futures keep Mon-Fri sessions and are never pooled with FX.
- Only sessions with an unusable close are dropped and counted (counts reported, nothing filled): a NULL close, and also a zero, negative or non-finite close (990x F3/F5: the harvester drops all of these as non-sessions; the registration is aligned to the code, not the other way round). AMENDED 2026-11-29 (990i, per the dispatch relayed by the parent as Moos's decision on 990h item 1, option c; I did not read the Slack message): the earlier wording also said holiday sessions are dropped, but the scorers never applied a holiday calendar. No holiday session is dropped: a Mon-Fri session with a positive close stays, 12-25 and 01-01 included. Holiday handling is DEFERRED until a verified FX holiday calendar is registered. A holiday-calendar prototype exists only as an uncommitted patch and moves the fitted values, so it is not applied.
- DESIGN CHOICE: a Saturday bar (USDJPY has some) merges into the following Monday the same way as Sunday. Open = earliest bar's open, close = Monday's close, high/low = extremes. A merged session counts once.

## 3. Close and regime
- Frozen close: session date for futures via America/New_York zoneinfo (Yahoo meta.gmtoffset is a fixed -18000).
- Yahoo's final partial-day bar is dropped in score runs.
- EGP regime split at the March 2024 float. DESIGN CHOICE: boundary 2024-03-07 (first session after the float, as in the addendum); sessions before it are "pre-float". EGP pairs are reported with and without jump days.
- DESIGN CHOICE, jump day: a session whose absolute log close-to-close return exceeds 5 x the trailing 60-session median absolute return (needs 60 prior sessions), plus 2024-03-06 and 2024-03-07 by date. Fixed here, not tuned later.

EGP float check (added after the harvest extension; data from the 2026-11-28 live harvest, 10y pull): the close series first prints the new level on 2024-03-07 for all three EGP pairs (USDEGP close 30.8722 on 03-06, 49.5302 on 03-07, log return +0.4727; EUREGP 33.5270 to 53.9800, +0.4763; GBPEGP 39.2351 to 63.0666, +0.4746). The 2024-03-06 bar itself carries post-float high and low (USDEGP high 50.7791, low 49.4149) with a stale pre-float close (30.8722). So close-to-close jump = 2024-03-07, consistent with a one-day stale close on the float day (CBE float 2024-03-06). Consequence: the 2024-03-06 high-low range is a post-float range sitting beside a pre-float close, so 03-06 is excluded from all scoring (it is already a fixed jump day above). The rule above holds unchanged.

## 4. Forecast
- Frozen v2 (scripts/ensemble.py, untouched) plus challengers on log-range (high-low) bands, same RangeSkill and coverage definitions as scripts/backtest_score.py (RangeSkill = 1 - mean Winkler 80% interval score / naive-range score).
- FX and metals each get their own pooled fit. No EGX parameter is carried over.
- DESIGN CHOICE, challengers: the naive-range and random-walk baselines and the #966 shrinkage candidate only, fixed before scoring. No closed route (width, volatility, conformal, ACI, GARCH-FHS, log-HAR, centre drift) is re-proposed.

## 5. Roll exclusion (futures proxy)
roll_window = +/-5 calendar days around first-notice and last-trade dates, all 12 months for silver (SI=F splices monthly: 0 mismatches at 4322a624). Last trade = third last business day of the delivery month (CME rulebook ch.113 gold, ch.112 silver), business day = a weekday not in exchange_holidays() (holiday rules recorded as metals_roll_window_rule in FROZEN_DEFINITIONS, scripts/fetch_fx_metals_store.py). AMENDMENT (990k k-1): the text first said "third last weekday"; the implemented last_trade_date() has always excluded exchange holidays, so the registered rule is amended to the business-day definition (Nov 2025: Nov 25, not Nov 26, because Thanksgiving Nov 27 is not a business day; the +/-5 window then also flags Nov 20); first notice = last business day of the prior month (third-party sources, consistent with the 2025-11-28 GC splice). Scorers drop the return ending on a flagged date. Recorded limitations: first-notice rule is third-party; CME holiday list unsourced. Narrow to +/-3 only if usable rows become a constraint.

## 6. Conversion-profit scoring
- Convert X to Y at slot start, hold to t+h, measure in EGP and USD. Net = gross log return minus round-trip cost. Act only when |predicted move| exceeds cost; otherwise abstain (counted). Implemented (990k k-2): the predicted move is the training mean; a bucket abstains before hold-out scoring when |training mean| <= the round-trip cost (reason training_mean_not_above_cost), and a triangle when |training mean| <= the cycle cost, which is 1.5 x the round-trip cost (reason training_mean_not_above_cycle_cost; the 1.5 choice follows section 12).
- Slots: day, week, month starts, plus day-of-week and month-of-year buckets.
- Cost grid 0.1 / 0.5 / 1 / 2 % round trip, every result labelled by grid value, until a dated retail USD/EGP buy/sell card is sourced. No zero-cost result is reported as profit. The 0.2% EGP retail round trip is an unverified working assumption.
- Benchmarks: hold-USD, hold-EGP, convert-at-slot-start. Skill = net minus benchmark, block-bootstrap CI.
- Product stays spot-only. Metals profit claims are not made. Taqabud: spot legs only, settlement by account credit valid, nothing deferred.

## 7. Hold-out
One untouched FX hold-out, fixed by date here. DESIGN CHOICE: sessions dated 2026-01-01 to the last matured session at scoring time. Training and descriptive work use sessions before 2026-01-01 only. Reasoning: leaves 2019-2025 for training (post-float EGP 2024-03-07 to 2025-12-31, about 1.8 years) and about eleven months held out; cluster count, not rows, is the bottleneck. Alternative for Moos: 2025-07-01 (longer hold-out, shorter post-float training). Never load a hold-out row before a fresh note.

## 8. Acceptance bar (same as EGX)
KEEP needs RangeSkill >= +0.10, coverage CI overlapping 0.75-0.85, n >= 30 matured rows and >= 10 cutoff clusters (a cluster counts only when every intended row has a realised close; gate per horizon). Keep rule relative to frozen v2 on the same rows; no KEEP is an adoption by itself. Under 10 mature clusters, output is counts only. A null result is reported as a result.

## 9. First descriptive cell set (no scoring in this task)
EURUSD, USDJPY, EGP=X (post-float only for EGP). Output when later run: v2 vs random-walk and range baselines, numbers only (n, mean interval score, RangeSkill, coverage, bootstrap 5000 reps seed 20261125), no verdict word. From plan item 6.5.

## 10. Open items
- Retail USD/EGP buy/sell card: unsourced.
- Spot metals source: none free and verified (FRED serves no LBMA; IBA/MyLBMA licence is a Muhammad decision, not pursued).
- Harvest of the five missing FX symbols: DONE in the fetcher (EURGBP, EURJPY, GBPEGP, USDSAR, USDAED are in FX_SYMBOLS of scripts/fetch_fx_metals_store.py). Still open: confirm that the scoring store holds all five series and record their file hashes.

## 11. First cell set as run (INS-IMPROVE-155)
Output: evaluation/fx_first_cells_descriptive.md/.json, produced by scripts/score_fx_descriptive.py from the 2026-11-28 harvest (not committed). Design choices made at run time (author's, for review): training block 2019-01-01 to 2025-12-31 only, hold-out rows dropped at load and never read; interval is on the h-session log close-to-close move (not on the window high-low range, which is not scored in this cut); v2 = frozen EGX k (1.15/1.28/1.20) times sigma60 times sqrt(h), not refit, naive k 1.2816; non-overlapping cutoffs every h sessions after 60 sessions of history; cluster = calendar month of the cutoff; EGP from 2024-03-07, 03-06 excluded, jump-day variant drops a row when a flagged jump falls in its sigma or realised window. No FX-fit challenger, #966 shrinkage or hold-out run here.

## 12. Conversion-profit scoring rule (INS-IMPROVE-158), written before any hold-out row is scored
Spec: Moos dispatch Slack 1795858029.067639 ts 1795870057.032869 (read): score which pair conversions over which time slot could gain, FX hold-out data, cost grid majors 0.07% and EGP retail 0.2%, triangular A->B->C->A versus direct, "worth it" = conservative (lower) edge gain > cost. Section 6 stays the parent rule. Items marked DESIGN CHOICE are the author's.
- Cost (DESIGN CHOICE on reading): the dispatch grid value is the ROUND-TRIP cost of a convert-and-hold-and-convert-back, majors 0.07%, any EGP pair (USDEGP, EUREGP, GBPEGP, SAREGP_DERIVED, AEDEGP_DERIVED) 0.2%. One leg = half. The section 6 grid 0.1/0.5/1/2% is also reported, labelled, for every cell. The 0.07% and 0.2% values are unverified working assumptions (no dated card sourced).
- Series: 8 majors/crosses and 5 EGP pairs (EGP post-float sessions only, 2024-03-06 excluded, all-rows variant only). Training = sessions before 2026-01-01; hold-out = sessions dated 2026-01-01 to the last matured session, partial UTC day dropped.
- Slots (DESIGN CHOICE): (a) day-of-week: h=1 session, start session weekday Mon..Fri (5 buckets); (b) week start: h=5, Monday start sessions; (c) month start: h=21, first session of each calendar month; (d) month-of-year: the month-start rows split by calendar month (counts only, expected under 10 clusters per bucket).
- Direction (fit on training only): d = sign of the training mean log return of that pair and slot bucket (d=+1 is long the base currency of the pair name, e.g. long EUR in EURUSD; -1 is short base). A bucket with fewer than 30 training rows abstains (counted).
- Edge: hold-out gain_i = d x 100 x log(close_end / close_start), in %. Conservative edge = 2.5th percentile of the bootstrap mean (iid over rows, 5000 reps, seed 20261125). lower_gt_cost = (conservative edge > cost). Rows with unrealised close are not scored.
- Gate (section 8 style): n >= 30 matured rows and >= 10 mature clusters (cluster = calendar month of the start session) per bucket, else counts only.
- Benchmarks reported alongside (numbers, no verdict): mean gross log return of always-long-base and always-short-base on the same hold-out rows.
- Triangular versus direct (DESIGN CHOICE): triangles EURJPY vs EURUSD x USDJPY; EURGBP vs EURUSD / GBPUSD; EUREGP vs EURUSD x USDEGP; GBPEGP vs GBPUSD x USDEGP. residual_t = log(direct close) - log(path close product) on dates where all three series have a session, in the hold-out. Direction fixed from the training mean residual sign. The cycle A->B->C->A executed at one instant has zero gross return except this residual; it uses 3 legs (cost 1.5 x the round-trip value of its class, the EGP value when any leg is EGP) against 1 round trip for direct. Gain compared as conservative edge (same bootstrap) of d x residual in % versus the cycle cost. The residual is presumed (a hypothesis, not isolated by a matched-time comparison) to be mostly a close-timing difference between independently quoted series (section 1 EURUSD check: gaps up to 0.57% on three dates; see evaluation/fx_eurusd_crosscheck_157.md), so it is reported as an identity residual, not a tradable gain.
- No zero-cost result is reported as profit. Metals are not used. No verdict word in the output; the boolean field lower_gt_cost is the pre-registered rule.

## 13. #966 shrinkage challenger on the FX hold-out (INS-IMPROVE-159), written before any shrinkage value is computed
Spec: Moos dispatch Slack 1795858029.067639 ts 1795870673.160189 (read): apply the #966 shrinkage challenger to the FX hold-out, fit on the 2019-2025 training block, score 2026+, same cells and keep rule as 156/157. The #966 rule is read from docs/round100_shrinkage_challenger_prereg.md on branch improve-100-shrinkage-prereg (head 067bdc98, read in full by the author). Items marked DESIGN CHOICE are the author's.
- Challenger (unchanged from #966): L = a x L_v2 + (1 - a) x q_lo, U = b x U_v2 + (1 - b) x q_hi. L_v2 = -half, U_v2 = +half, half = frozen v2 k x sigma60 x sqrt(h) x 100 (percent of the h-session log move; v2 k unchanged). If L >= U the row is scored with the v2 interval and listed (counted) as crossed.
- Baseline (DESIGN CHOICE on the FX mapping): for series s, horizon h (S = 1, 5, 21 sessions), cutoff session index i: moves m(t) = 100 x log(close(t+S) / close(t)) (log percent, the unit of the 155/156/157 rows, not #966's simple percent) over the 250 most recent t with t + S <= i, so every move had matured at the cutoff. q_lo and q_hi = 10th and 90th percentiles, linear interpolation at index (n-1) x p. Fewer than 125 usable moves: the row is excluded and listed with reason "short history". EGP series use post-float sessions only (2024-03-07 on, 2024-03-06 excluded); in the jump-excluded variant, moves whose window contains a flagged jump day are also left out of the baseline.
- Fit (DESIGN CHOICE on pooling): ONE shared pair (a, b), grid 0, 0.05, ..., 1.0 each (21 x 21), tie goes to the larger weights, objective = mean 80% Winkler interval score over the pooled covered training rows of EURUSD, USDJPY and USDEGP and the three horizons. SAREGP_DERIVED and AEDEGP_DERIVED are not in the fit (derived from USDEGP, would double count) but are scored with the same pair, descriptive only. Training rows = the 155/157 non-overlapping rows (cutoffs every h sessions from index 60) whose realised close is dated before 2026-01-01. Fewer than 100 pooled covered rows: no fit, counts only.
- Scoring: same hold-out rows, session rules, gates and keep rule as 156/157: zero-move falsification gate first; counts only under 10 fully mature clusters; KEEP-ELIGIBLE needs challenger RangeSkill vs naive >= +0.10, challenger coverage CI overlapping 0.75-0.85, n >= 30, >= 10 clusters, and the challenger-minus-v2 RangeSkill CI lower bound > 0 on the same rows (157 condition). 5000 reps, seed 20261125. Derived cross-rates are descriptive only. Numbers only, no verdict word beyond the registered keep label.
- A KEEP is not an adoption. No hold-out row is read for the fit.
