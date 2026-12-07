# 174 timestamp check (descriptive)

20 items, Mubasher stamp (Cairo-local) vs EGX NewsDetails date (date only, no time shown).
- Sample: scripts/sample_timestamp_check.py (seed 20261125) gave 15 items (no Fri/Sat stamps exist in the 34 JSONLs: 0 of all stamped items). The 5 extra after-close items (one per year) come from scripts/sample_timestamp_extra.py, same seed. Design choice of the author.
- EGX NewsID is NOT the attachment filename prefix (tested: 8 prefixes pointed at unrelated items). Items were found by EGX NewsSearch by ISIN and a date window, then matched by headline and read from NewsDetails.
- Results: results.json; run scripts/timestamp_check.py. Test: scripts/test_timestamp_check.py.
Rule compared: 173 session rule (>=14:30 Cairo, Sun-Thu next session).
