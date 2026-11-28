import datetime as dt, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import timestamp_check as T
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


if __name__ == "__main__":
    test_all()
    print("1 passed")
