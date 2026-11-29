import datetime as dt, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import timestamp_check as T
import sample_timestamp_check as SS
import disclosure_counts as DC
D = dt.date


def test_all():
    S = lambda s: dt.datetime.strptime(s, "%Y-%m-%d %H:%M")
    # Mon 2024-11-11 14:36 after close: rule -> Tue 12
    assert T.rule_date(S("2024-11-11 14:36")) == D(2024, 11, 12)
    assert T.rule_date(S("2024-11-11 14:29")) == D(2024, 11, 11)
    assert T.rule_date(S("2026-04-06 14:30")) == D(2026, 4, 7)  # boundary
    assert T.rule_date(S("2025-06-26 15:00")) == D(2025, 6, 29)  # Thu -> Sun
    assert T.rule_date(S("2025-06-27 10:00")) == D(2025, 6, 29)  # Fri -> Sun
    assert T.classify(S("2024-11-11 14:36"), D(2024, 11, 11)) == ("agree", "differs")
    assert T.classify(S("2022-03-20 14:40"), D(2022, 3, 21)) == ("off_by_one_session", "same")
    assert T.classify(S("2025-06-25 14:40"), D(2025, 6, 29)) == ("disagree", "differs")
    assert T.classify(S("2025-06-26 14:40"), D(2025, 6, 29)) == ("off_by_one_session", "same")


def test_992a_strata_use_the_shared_cutoff():
    S = lambda s: dt.datetime.strptime(s, "%Y-%m-%d %H:%M")
    assert SS.cls(S("2026-04-06 14:29")) == "pre-close trading day"
    assert SS.cls(S("2026-04-06 14:30")) == "after-close trading day"   # was pre-close before 992a
    assert SS.cls(S("2026-04-06 14:31")) == "after-close trading day"
    assert SS.cls(S("2026-04-10 10:00")) == "Friday or Saturday"
    # every minute of a trading day: the stratum agrees with the session rule (after-close <=> next day)
    for hh in range(0, 24):
        for mm in (0, 29, 30, 31, 59):
            t = S("2026-04-06 %02d:%02d" % (hh, mm))
            advanced = DC.session_date(t) != t.date().isoformat()
            assert (SS.cls(t) == "after-close trading day") == advanced, t
    # a 14:30 record lands on the next session (2026-04-07) and in the after-close pool
    assert DC.session_date(S("2026-04-06 14:30")) == "2026-04-07"


if __name__ == "__main__":
    test_all()
    test_992a_strata_use_the_shared_cutoff()
    print("2 passed")
