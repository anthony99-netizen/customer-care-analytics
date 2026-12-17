"""Add the newest days of contact center data, like the weekly exports from the phone/chat system (ACD),
the email queue, the survey tool and the WFM adherence report.

Run:  python update_data.py              # adds every day up to last Sunday
      python update_data.py 2026-12-13   # adds every day up to that date

It picks up where data/ ends: the same brands, growth and seasons, the same flat roster (the fix in the
recommendations hasn't been adopted yet), and the email backlog carried over from the last day.
History is never rewritten, only appended. Every day uses its own fixed seed, so running it twice,
or a week late, gives the same rows. Warranty claims and units sold are a monthly product export,
so they are not part of the weekly refresh.
"""
import sys
import numpy as np
import pandas as pd
from generate_data import (OUT, ACD_COLS, STAFF_COLS, EMAIL_COLS, REASON_COLS, ADH_COLS, daily_contacts, scheduled,
                           simulate_intervals, email_day, reason_rows, adherence_week)

SEED = 7


def last_sunday(today):
    return today - pd.Timedelta(days=(today.dayofweek + 1) % 7)


def day_rng(d, *extra):
    return np.random.default_rng([SEED, int(d.strftime("%Y%m%d")), *extra])


def append(out, name, rows, cols):
    if rows:
        pd.DataFrame(rows, columns=cols).to_csv(out / f"{name}.csv", mode="a", header=False, index=False, date_format="%Y-%m-%d")


def update(through, out=OUT):
    email = pd.read_csv(out / "email_daily.csv", parse_dates=["date"])
    plan = pd.read_csv(out / "roster_plan.csv").set_index(["month", "channel"]).capacity
    weeks = pd.read_csv(out / "adherence_weekly.csv", parse_dates=["week"]).week
    days = pd.date_range(email.date.max() + pd.Timedelta(days=1), through, freq="D")
    if days.empty:
        print(f"Data already runs through {email.date.max().date()}; nothing to add.")
        return 0
    backlog = int(email.backlog_end.iloc[-1])
    acd, staff, em, reasons, adh = [], [], [], [], []
    for d in days:
        rng = day_rng(d)
        daily = pd.DataFrame(daily_contacts(d, rng), columns=["date", "brand", "channel", "contacts"])
        day_sl = {}
        for ch in ("chat", "phone"):  # same order as generate_data.py
            a, s = simulate_intervals(d, ch, daily[daily.channel == ch], scheduled(plan[(d.month, ch)], d), rng)
            acd += a
            staff += s
            day_sl[ch] = sum(r[7] for r in a) / max(1, sum(r[4] for r in a))
        row, backlog = email_day(d, int(daily[daily.channel == "email"].contacts.sum()), backlog, plan[(d.month, "email")], rng)
        em.append(row)
        for r in daily.itertuples():
            reasons += reason_rows(d, r.brand, r.channel, r.contacts, day_sl.get(r.channel, .8), rng)
    # Adherence is a weekly report: add each week (Monday start) once its Sunday is in the data.
    for w in pd.date_range(weeks.max() + pd.Timedelta(days=7), days[-1] - pd.Timedelta(days=6), freq="W-MON"):
        adh += adherence_week(w, day_rng(w, 1))
    append(out, "acd_intervals", acd, ACD_COLS)
    append(out, "staffing", staff, STAFF_COLS)
    append(out, "email_daily", em, EMAIL_COLS)
    append(out, "contact_reasons", reasons, REASON_COLS)
    append(out, "adherence_weekly", adh, ADH_COLS)
    print(f"Added {days[0].date()} to {days[-1].date()}: {sum(r[4] for r in acd):,} phone+chat contacts, "
          f"{sum(r[1] for r in em):,} emails, {len(adh) // 36} adherence weeks")
    return len(days)


if __name__ == "__main__":
    through = pd.Timestamp(sys.argv[1]) if len(sys.argv) > 1 else last_sunday(pd.Timestamp.now(tz="America/Denver").tz_localize(None).normalize())
    update(through)
