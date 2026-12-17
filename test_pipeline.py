"""Quick tests for the weekly pipeline. Run: python test_pipeline.py"""
import shutil, tempfile
from pathlib import Path
import pandas as pd
from checks import run_checks, COLUMNS
from update_data import update

DATA = Path(__file__).parent / "data"
FILES = [*COLUMNS, "roster_plan"]


def copy_data():
    d = Path(tempfile.mkdtemp())
    for f in FILES:
        shutil.copy(DATA / f"{f}.csv", d)
    return d


def read(d):
    return {f: (d / f"{f}.csv").read_text() for f in FILES}


def failed(d):
    return [n for n, bad, _ in run_checks(d) if bad]


# One update of 14 days must equal two weekly updates: re-runs and late runs give the same data.
a, b = copy_data(), copy_data()
end = pd.Timestamp(pd.read_csv(DATA / "email_daily.csv").date.max())
update(end + pd.Timedelta(days=14), a)
update(end + pd.Timedelta(days=7), b)
assert update(end + pd.Timedelta(days=7), b) == 0, "running the same week twice adds nothing"
update(end + pd.Timedelta(days=14), b)
assert read(a) == read(b), "chunked updates must match one big update"
assert not failed(a), "updated data must pass every check"

# A broken file must fail: drop one half hour of calls, and the ACD no longer ties to the contact reasons.
lines = (a / "acd_intervals.csv").read_text().splitlines(keepends=True)
(a / "acd_intervals.csv").write_text("".join(lines[:-1]))
assert failed(a) == ["Phone and chat contacts tie out between the ACD and the contact reason export"], failed(a)

# A day missing from the email export must fail two checks: a gap in the dates and the backlog roll-forward.
c = copy_data()
lines = (c / "email_daily.csv").read_text().splitlines(keepends=True)
(c / "email_daily.csv").write_text("".join(lines[:100] + lines[101:]))
assert "No missing days, and every file ends on the same day" in failed(c), failed(c)
print("All pipeline tests passed")
