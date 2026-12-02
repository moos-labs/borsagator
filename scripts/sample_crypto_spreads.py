#!/usr/bin/env python3
"""Round 147 s.6: spread sampler for BTC-USD and ETH-USD top of book on
Coinbase Exchange and Kraken (public tickers, no key). Stdlib only.
One run = one snapshot: appends one JSON line per venue/pair to a JSONL
file (default evaluation/crypto_spread_samples.jsonl). A failed or
invalid quote is recorded as a row with "error" and no spread, never
dropped and never imputed. Run hourly for 7+ days (see
docs/round147_crypto_cost_sourcing.md).

  python3 scripts/sample_crypto_spreads.py [--out PATH]      # snapshot
  python3 scripts/sample_crypto_spreads.py --summarise PATH  # counts, and
      percentiles only once a series holds >= MIN_SAMPLES valid samples

Missed hours (989a item 5). `--summarise` lists, per venue/pair, every UTC clock hour with
no VALID sample, by timestamp (YYYY-MM-DDTHH:00:00Z), never filled. Rule: a run belongs to the
UTC clock hour its ts_utc falls in (minutes and seconds are ignored, so ordinary start jitter
around the :17 cron minute does not matter). The expected hours are every hour from the hour
of the series' first row to the hour of its last row. An hour is "missing" when it has no row
at all (the run did not happen or wrote nothing), and "error_only" when it has rows but none
valid. `multi_row_hours` lists hours holding 2+ rows, which is what a run delayed across an
hour boundary looks like next to its missing hour. Hours after the last row are not listed.

Descriptive only. No conversion edge is computed anywhere here.
"""
import datetime as dt
import json
import math
import os
import sys
import urllib.request

SOURCES = [  # (venue, pair, url)
    ("coinbase", "BTC-USD", "https://api.exchange.coinbase.com/products/BTC-USD/ticker"),
    ("coinbase", "ETH-USD", "https://api.exchange.coinbase.com/products/ETH-USD/ticker"),
    ("kraken", "BTC-USD", "https://api.kraken.com/0/public/Ticker?pair=XBTUSD"),
    ("kraken", "ETH-USD", "https://api.kraken.com/0/public/Ticker?pair=ETHUSD"),
]
MIN_SAMPLES = 168  # 7 days hourly
PCTS = (5, 25, 50, 75, 95, 99)


def http_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))


def parse_quote(venue, payload):
    """Returns (bid, ask, venue_time_or_None). Raises ValueError."""
    if venue == "coinbase":
        return float(payload["bid"]), float(payload["ask"]), payload.get("time")
    if venue == "kraken":
        if payload.get("error"):
            raise ValueError("kraken error: %s" % payload["error"])
        res = payload["result"]
        if len(res) != 1:
            raise ValueError("kraken result has %d keys" % len(res))
        t = next(iter(res.values()))
        return float(t["b"][0]), float(t["a"][0]), None
    raise ValueError("unknown venue %r" % venue)


def make_row(venue, pair, ts, bid=None, ask=None, vtime=None, error=None):
    row = {"ts_utc": ts, "venue": venue, "pair": pair, "bid": bid,
           "ask": ask, "venue_time": vtime}
    if error is None:
        if not (math.isfinite(bid) and math.isfinite(ask)):
            # 989a item 7: float("Infinity") parses and passes the sign checks
            error = "non-finite bid/ask"
        elif not (bid > 0 and ask > 0):
            error = "non-positive bid/ask"
        elif ask < bid:
            error = "crossed book (ask < bid)"
        else:
            mid = (bid + ask) / 2.0
            spread = (ask - bid) / mid * 1e4
            if not (math.isfinite(mid) and math.isfinite(spread)):
                error = "non-finite mid/spread"
    # a non-finite quote is never stored (json would write NaN/Infinity, not valid JSON)
    for k in ("bid", "ask"):
        if row[k] is not None and not math.isfinite(row[k]):
            row[k] = None
    if error:
        row.update(mid=None, spread_bp=None, error=error)
    else:
        row.update(mid=mid, spread_bp=spread, error=None)
    return row


def snapshot(fetch=http_json, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    ts = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = []
    for venue, pair, url in SOURCES:
        try:
            bid, ask, vt = parse_quote(venue, fetch(url))
            rows.append(make_row(venue, pair, ts, bid, ask, vt))
        except Exception as e:  # recorded, not dropped
            rows.append(make_row(venue, pair, ts, error="%s: %s" % (type(e).__name__, e)))
    return rows


def append(path, rows):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, sort_keys=True) + "\n")


def percentile(sorted_vals, p):
    """Nearest-rank percentile of an ascending list."""
    k = max(1, math.ceil(p / 100.0 * len(sorted_vals)))
    return sorted_vals[k - 1]


def hour_of(ts):
    """UTC clock hour of a ts_utc string, as a datetime."""
    return dt.datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(minute=0, second=0)


def hour_gaps(all_ts, valid_ts):
    """-> (missing, error_only, multi_row) lists of YYYY-MM-DDTHH:00:00Z strings over every
    hour from the first to the last row's hour (rule in the module docstring)."""
    if not all_ts:
        return [], [], []
    count, vcount = {}, {}
    for t in all_ts:
        h = hour_of(t)
        count[h] = count.get(h, 0) + 1
    for t in valid_ts:
        h = hour_of(t)
        vcount[h] = vcount.get(h, 0) + 1
    h, last = min(count), max(count)
    missing, err_only, multi = [], [], []
    while h <= last:
        s = h.strftime("%Y-%m-%dT%H:00:00Z")
        if h not in count:
            missing.append(s)
        elif h not in vcount:
            err_only.append(s)
        if count.get(h, 0) >= 2:
            multi.append(s)
        h += dt.timedelta(hours=1)
    return missing, err_only, multi


def summarise(path):
    series = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            r = json.loads(line)
            s = series.setdefault((r["venue"], r["pair"]), {"valid": [], "errors": 0, "first": r["ts_utc"], "last": r["ts_utc"],
                                                           "all_ts": [], "valid_ts": []})
            s["last"] = r["ts_utc"]
            s["all_ts"].append(r["ts_utc"])
            sp = r.get("spread_bp")
            if r.get("error") or sp is None or not math.isfinite(sp):   # 989a item 7: a non-finite spread is never valid
                s["errors"] += 1
            else:
                s["valid"].append(sp)
                s["valid_ts"].append(r["ts_utc"])
    out = {}
    for k in sorted(series):
        s = series[k]
        v = sorted(s["valid"])
        e = {"n_valid": len(v), "n_error": s["errors"], "first": s["first"], "last": s["last"]}
        e["missing_hours"], e["error_only_hours"], e["multi_row_hours"] = hour_gaps(s["all_ts"], s["valid_ts"])
        if len(v) >= MIN_SAMPLES:
            e["spread_bp_percentiles"] = {str(p): percentile(v, p) for p in PCTS}
        else:
            e["note"] = "counts only: %d of %d valid samples" % (len(v), MIN_SAMPLES)
        out["%s %s" % k] = e
    return out


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--summarise" in argv:
        print(json.dumps(summarise(argv[argv.index("--summarise") + 1]), indent=1))
        return 0
    out = "evaluation/crypto_spread_samples.jsonl"
    if "--out" in argv:
        out = argv[argv.index("--out") + 1]
    rows = snapshot()
    append(out, rows)
    for r in rows:
        print("%s %s %s bid=%s ask=%s spread_bp=%s %s" % (
            r["ts_utc"], r["venue"], r["pair"], r["bid"], r["ask"],
            "n/a" if r["spread_bp"] is None else "%.4f" % r["spread_bp"],
            r["error"] or ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
