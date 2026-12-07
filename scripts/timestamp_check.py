"""174: compare Mubasher stamp (Cairo-local) with the EGX NewsDetails date.
Descriptive only. Reads docs/timestamp_check/results.json (ticker, mubasher
id, stamp, EGX NewsID, EGX date dd/mm/yyyy; EGX shows a date, no time).
Two comparisons per item:
  vs_stamp_date: agree (same calendar date) / off_by_one_session (EGX date is
    the next Sun-Thu day after the stamp date) / disagree (anything else)
  vs_rule: session date by the 173 rule (>=14:30 -> next Sun-Thu day) vs EGX
    date: same / differs
Stdlib only."""
import datetime as dt, json, os
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLOSE = 14 * 60 + 30
TRADING = {6, 0, 1, 2, 3}  # Sun, Mon..Thu (python weekday: Mon=0)


def next_trading(d):
    d += dt.timedelta(days=1)
    while d.weekday() not in TRADING:
        d += dt.timedelta(days=1)
    return d


def rule_date(stamp):
    d = stamp.date()
    if d.weekday() not in TRADING or stamp.hour * 60 + stamp.minute >= CLOSE:
        return next_trading(d)
    return d


def classify(stamp, egx):
    sd = stamp.date()
    if egx == sd:
        a = "agree"
    elif egx == next_trading(sd):
        a = "off_by_one_session"
    else:
        a = "disagree"
    return a, ("same" if rule_date(stamp) == egx else "differs")


def main():
    rows = json.load(open(os.path.join(ROOT, "docs/timestamp_check/results.json")))
    tally = {}
    for t, _mid, st, nid, ed in rows:
        s = dt.datetime.strptime(st, "%d-%b-%Y %H:%M")
        e = dt.datetime.strptime(ed, "%d/%m/%Y").date()
        a, r = classify(s, e)
        ph = "after" if s.hour * 60 + s.minute >= CLOSE else "pre"
        tally[(ph, a, r)] = tally.get((ph, a, r), 0) + 1
        print(t, s.strftime("%a %Y-%m-%d %H:%M"), "EGX", nid, e, e.strftime("%a"), a, "rule:" + r)
    for k in sorted(tally):
        print(k, tally[k])


if __name__ == "__main__":
    main()
