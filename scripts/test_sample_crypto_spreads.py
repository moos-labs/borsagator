#!/usr/bin/env python3
"""Tests for the crypto spread sampler. Fixed synthetic payloads, no network."""
import datetime as dt
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sample_crypto_spreads as S  # noqa: E402

NOW = dt.datetime(2026, 11, 28, 12, 0, 0, tzinfo=dt.timezone.utc)


def fake(url):
    if "coinbase" in url:
        return {"bid": "100.00", "ask": "100.10", "time": "t"}
    return {"error": [], "result": {"XXBTZUSD": {"b": ["200.0", "1", "1"], "a": ["200.2", "1", "1"]}}}


class T(unittest.TestCase):
    def test_spread_math(self):
        r = S.make_row("v", "P", "ts", 100.0, 100.10)
        self.assertAlmostEqual(r["mid"], 100.05)
        self.assertAlmostEqual(r["spread_bp"], 0.10 / 100.05 * 1e4, places=9)
        self.assertIsNone(r["error"])
        z = S.make_row("v", "P", "ts", 100.0, 100.0)   # locked book: valid, 0 bp
        self.assertEqual((z["spread_bp"], z["error"]), (0.0, None))

    def test_invalid_quotes_recorded_not_dropped(self):
        c = S.make_row("v", "P", "ts", 100.1, 100.0)
        self.assertEqual((c["spread_bp"], c["error"]), (None, "crossed book (ask < bid)"))
        n = S.make_row("v", "P", "ts", 0.0, 1.0)
        self.assertEqual(n["error"], "non-positive bid/ask")

    def test_parse_quote(self):
        self.assertEqual(S.parse_quote("coinbase", {"bid": "1", "ask": "2", "time": "t"}), (1.0, 2.0, "t"))
        self.assertEqual(S.parse_quote("kraken", fake("kraken"))[:2], (200.0, 200.2))
        with self.assertRaises(ValueError):
            S.parse_quote("kraken", {"error": ["EQuery:Unknown asset pair"], "result": {}})
        two = {"error": [], "result": {"A": {"b": ["1"], "a": ["2"]}, "B": {"b": ["1"], "a": ["2"]}}}
        with self.assertRaises(ValueError):
            S.parse_quote("kraken", two)
        with self.assertRaises(ValueError):
            S.parse_quote("other", {})

    def test_snapshot_rows_and_failure_listed(self):
        rows = S.snapshot(fake, NOW)
        self.assertEqual(len(rows), 4)
        self.assertEqual({r["ts_utc"] for r in rows}, {"2026-11-28T12:00:00Z"})
        self.assertEqual(sorted((r["venue"], r["pair"]) for r in rows),
                         [("coinbase", "BTC-USD"), ("coinbase", "ETH-USD"), ("kraken", "BTC-USD"), ("kraken", "ETH-USD")])

        def boom(url):
            if "ETH" in url or "pair=ETH" in url:
                raise OSError("down")
            return fake(url)
        rows = S.snapshot(boom, NOW)
        bad = [r for r in rows if r["error"]]
        self.assertEqual(len(rows), 4)
        self.assertEqual(sorted(r["pair"] for r in bad), ["ETH-USD", "ETH-USD"])
        self.assertTrue(all(r["spread_bp"] is None and r["error"].startswith("OSError") for r in bad))

    def test_append_and_summarise_counts_then_percentiles(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "sub", "s.jsonl")
            for i in range(3):
                S.append(p, S.snapshot(fake, NOW + dt.timedelta(hours=i)))
            with open(p) as f:
                self.assertEqual(len(f.readlines()), 12)      # appended, not overwritten
            out = S.summarise(p)
            e = out["coinbase BTC-USD"]
            self.assertEqual((e["n_valid"], e["n_error"]), (3, 0))
            self.assertIn("counts only", e["note"])
            self.assertNotIn("spread_bp_percentiles", e)
            # exactly MIN_SAMPLES valid rows unlock percentiles (boundary)
            q = os.path.join(d, "q.jsonl")
            rows = [S.make_row("v", "P", (NOW + dt.timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M:%SZ"), 100.0, 100.0 + (i + 1) * 0.01)
                    for i in range(S.MIN_SAMPLES)]   # 989a: ts are now parsed by the missed-hour rule, so they are real timestamps
            S.append(q, rows)
            self.assertIn("spread_bp_percentiles", S.summarise(q)["v P"])
            q2 = os.path.join(d, "q2.jsonl")
            S.append(q2, rows[:-1])
            self.assertNotIn("spread_bp_percentiles", S.summarise(q2)["v P"])

    def test_989a_non_finite_quotes(self):
        for bid, ask in ((100.0, float("inf")), (float("inf"), float("inf")), (float("-inf"), 100.0), (float("nan"), 100.0)):
            r = S.make_row("v", "P", "ts", bid, ask)
            self.assertIsNotNone(r["error"], (bid, ask))
            self.assertEqual((r["mid"], r["spread_bp"]), (None, None))
            for k in ("bid", "ask"):
                self.assertTrue(r[k] is None or r[k] == r[k] and abs(r[k]) != float("inf"))
            json.loads(json.dumps(r, allow_nan=False))      # standard JSON, no NaN/Infinity token
        self.assertEqual(S.make_row("v", "P", "ts", 100.0, float("inf"))["error"], "non-finite bid/ask")
        # finite inputs whose derived mid overflows
        o = S.make_row("v", "P", "ts", 1.2e308, 1.7e308)
        self.assertEqual((o["error"], o["mid"], o["spread_bp"]), ("non-finite mid/spread", None, None))
        # ordinary finite quote stays valid
        self.assertIsNone(S.make_row("v", "P", "ts", 100.0, 100.1)["error"])
        # via the real parse path: Coinbase strings "Infinity"
        bid, ask, _ = S.parse_quote("coinbase", {"bid": "100", "ask": "Infinity"})
        self.assertEqual(S.make_row("coinbase", "P", "ts", bid, ask)["error"], "non-finite bid/ask")
        # an old stored row with a non-finite spread is counted as an error, not a valid sample
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.jsonl")
            with open(p, "w") as f:
                f.write('{"ts_utc": "2026-11-28T12:00:00Z", "venue": "v", "pair": "P", "spread_bp": Infinity, "error": null}\n')
            e = S.summarise(p)["v P"]
            self.assertEqual((e["n_valid"], e["n_error"]), (0, 1))

    def test_989a_missing_hours_by_timestamp(self):
        def row(ts, err=None):
            return S.make_row("v", "P", ts, None if err else 100.0, None if err else 100.1, error=err)
        rows = [row("2026-11-29T00:17:00Z"), row("2026-11-29T02:17:00Z"),            # 01:xx missing
                row("2026-11-29T03:40:00Z"),                                        # jitter inside hour 03: not a gap
                row("2026-11-29T04:17:00Z", err="OSError: down"),                   # hour 04: error only
                row("2026-11-29T05:05:00Z"), row("2026-11-29T05:59:59Z"),           # hour 05: two rows
                row("2026-11-29T07:17:00Z")]                                        # hour 06 missing
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.jsonl")
            S.append(p, rows)
            e = S.summarise(p)["v P"]
        self.assertEqual(e["missing_hours"], ["2026-11-29T01:00:00Z", "2026-11-29T06:00:00Z"])
        self.assertEqual(e["error_only_hours"], ["2026-11-29T04:00:00Z"])
        self.assertEqual(e["multi_row_hours"], ["2026-11-29T05:00:00Z"])
        self.assertEqual((e["n_valid"], e["n_error"]), (6, 1))
        self.assertEqual(S.hour_gaps([], []), ([], [], []))
        # the last hour is checked too: an error-only or multi-row final hour is reported
        _, eo, mu = S.hour_gaps(["2026-11-29T00:17:00Z", "2026-11-29T01:17:00Z", "2026-11-29T01:18:00Z"], ["2026-11-29T00:17:00Z"])
        self.assertEqual((eo, mu), (["2026-11-29T01:00:00Z"], ["2026-11-29T01:00:00Z"]))
        # the gap rule crosses midnight and month ends
        m, _, _ = S.hour_gaps(["2026-11-30T22:30:00Z", "2026-12-01T01:30:00Z"], ["2026-11-30T22:30:00Z", "2026-12-01T01:30:00Z"])
        self.assertEqual(m, ["2026-11-30T23:00:00Z", "2026-12-01T00:00:00Z"])

    def test_percentile_nearest_rank(self):
        v = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
        self.assertEqual(S.percentile(v, 50), 5)
        self.assertEqual(S.percentile(v, 51), 6)
        self.assertEqual(S.percentile(v, 99), 10)
        self.assertEqual(S.percentile(v, 5), 1)

    def test_fee_json_is_well_formed(self):
        p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "evaluation", "crypto_fee_schedules.json")
        d = json.load(open(p))
        k = d["kraken"]["spot_maker_taker_pct"]
        self.assertEqual(len(k), 17)
        self.assertEqual(k["1 ($0+)"], [0.40, 0.80])
        tk = [v[1] for v in k.values()]
        self.assertEqual(tk, sorted(tk, reverse=True))    # taker falls with tier
        self.assertNotIn("NOT_OBTAINED", d["coinbase"])
        c = d["coinbase"]["full_tier_table"]["spot_maker_taker_pct"]
        self.assertEqual(len(c), 12)
        self.assertEqual(c["Intro (>= $0)"], [0.50, 0.90])
        self.assertEqual(c["Advanced 1 ($10K)"], [0.35, 0.75])
        ct = [v[1] for v in c.values()]
        self.assertEqual(ct, sorted(ct))   # listed VIP 8 first, so taker rises down the page
        self.assertEqual(d["coinbase"]["full_tier_table"]["sub_10K_rate"]["taker_pct"], 0.9)

    def test_workflow_file_shape(self):
        w = open(os.path.join(os.path.dirname(__file__), "..", ".github", "workflows", "crypto-spread-sampler.yml")).read()
        self.assertIn('cron: "17 * * * *"', w)
        self.assertIn("workflow_dispatch:", w)
        self.assertIn("scripts/sample_crypto_spreads.py --out evaluation/crypto_spread_samples.jsonl", w)
        self.assertIn("contents: write", w)
        self.assertIn("pull-requests: write", w)
        # 989c c-1: no direct push to the default branch; rows go to a staging branch and a PR
        self.assertIn("staging/crypto-spread-", w)
        self.assertIn("gh pr create", w)
        self.assertIn("gh pr merge", w)
        self.assertNotIn("git pull --rebase", w)
        self.assertNotIn("--force", w)
        self.assertNotIn("git push --", w)
        self.assertNotIn("git push &&", w)
        self.assertNotIn("git push origin HEAD", w)
        self.assertIn("upload-artifact", w)
        self.assertEqual(w.count("git push"), 1)
        self.assertIn('git push origin "$branch"', w)
        self.assertNotIn("secrets.", w)
        self.assertNotIn("openai", w.lower())
        self.assertNotIn("anthropic", w.lower())


if __name__ == "__main__":
    unittest.main()
