"""Draw the 5 extra after-close items (one per year 2022-2026) that top the
174 sample up to 20. Seed 20261125. Eligible: after-close stamp (>=14:30),
ISIN present in item text, ticker-year not already in sample.json.
Descriptive helper only."""
import datetime as dt, glob, json, os, random, re
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    rng = random.Random(20261125)
    base = json.load(open(os.path.join(ROOT, "docs/timestamp_check/sample.json")))
    used = {(i["ticker"], i["year"]) for i in base}
    usedids = {i["mubasher_id"] for i in base}
    pool = {}
    for f in sorted(glob.glob(os.path.join(ROOT, "docs/disclosure_harvest/full/ann2/*.jsonl"))):
        t = os.path.basename(f)[:-6]
        for line in open(f):
            r = json.loads(line)
            try:
                d = dt.datetime.strptime(r["date"], "%d-%b-%Y %H:%M")
            except ValueError:
                continue
            if d.hour * 60 + d.minute < 870 or r["id"] in usedids or (t, d.year) in used:
                continue
            m = re.search(r"ISIN\s*Code\s*:\s*(EGS\w{9})", r["text"])
            if m:
                pool.setdefault(d.year, []).append((t, r["id"], r["date"], m.group(1), r["headline"][:70]))
    for y in (2022, 2023, 2024, 2025, 2026):
        print(y, rng.choice(pool[y]))


if __name__ == "__main__":
    main()
