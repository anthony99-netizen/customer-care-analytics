"""Data quality checks. Run before any analysis: a service level built on bad data is worse than no number.

Run:  python checks.py      (analyze.py also runs these first and stops if one fails)
Each check returns how many rows break the rule; 0 means it passed.
"""
import pandas as pd
from pathlib import Path

DATA = Path(__file__).parent / "data"
COLUMNS = {
    "acd_intervals": ["date", "interval", "brand", "channel", "offered", "answered", "abandoned", "answered_30s", "handle_sec", "wait_sec"],
    "staffing": ["date", "interval", "channel", "scheduled_agents", "available_agents"],
    "email_daily": ["date", "received", "responded", "responded_24h", "backlog_end"],
    "contact_reasons": ["date", "brand", "channel", "reason", "contacts", "resolved_first_contact", "surveys", "satisfied"],
    "agents": ["agent_id", "team"],
    "adherence_weekly": ["week", "agent_id", "scheduled_min", "adherent_min"],
    "products": ["sku", "brand", "product", "category", "price", "unit_cost"],
}
INTERVALS = 24  # half hours from 8:00 to 20:00


def run_checks(data=DATA):
    t = {n: pd.read_csv(Path(data) / f"{n}.csv") for n in COLUMNS}
    missing = {n: set(c) - set(t[n].columns) for n, c in COLUMNS.items()}
    if any(missing.values()):  # nothing below can run without the columns
        return [("Every file has its expected columns", sum(map(len, missing.values())), str(missing))]
    a, s, e, r, ag, ad, p = (t[n] for n in COLUMNS)
    for df, c in [(a, "date"), (s, "date"), (e, "date"), (r, "date"), (ad, "week")]:
        df[c] = pd.to_datetime(df[c])

    # Phone and chat contacts must tie out: the ACD's offered contacts per day, brand and channel
    # = the contacts the survey/reason export counted for that day, brand and channel.
    acd_day = a.groupby(["date", "brand", "channel"]).offered.sum()
    cr_day = r[r.channel != "email"].groupby(["date", "brand", "channel"]).contacts.sum()
    tie = acd_day.to_frame().join(cr_day, how="outer").fillna(0)
    # Email backlog rolls forward: today's backlog = yesterday's + received - responded.
    e = e.sort_values("date")
    roll = (e.backlog_end.shift() + e.received - e.responded != e.backlog_end).iloc[1:]
    weeks = ad.groupby("week").agent_id.nunique()
    gaps = lambda d: int(d.drop_duplicates().sort_values().diff().dt.days.gt(1).sum())

    checks = [
        ("Every file has its expected columns", 0, ""),
        ("No blank dates, half hours, brands, channels or agent IDs",
         int(a[["date", "interval", "brand", "channel"]].isna().sum().sum() + s[["date", "interval", "channel"]].isna().sum().sum()
             + e.date.isna().sum() + r[["date", "brand", "channel", "reason"]].isna().sum().sum() + ad[["week", "agent_id"]].isna().sum().sum()), ""),
        ("No duplicate rows (one row per half hour per brand and channel, one per day, one per agent per week)",
         int(a.duplicated(["date", "interval", "brand", "channel"]).sum() + s.duplicated(["date", "interval", "channel"]).sum()
             + e.date.duplicated().sum() + r.duplicated(["date", "brand", "channel", "reason"]).sum() + ad.duplicated(["week", "agent_id"]).sum()), ""),
        ("Only known brands, channels and agents",
         int((~a.brand.isin(p.brand)).sum() + (~r.brand.isin(p.brand)).sum() + (~a.channel.isin(["phone", "chat"])).sum()
             + (~s.channel.isin(["phone", "chat"])).sum() + (~r.channel.isin(["phone", "chat", "email"])).sum() + (~ad.agent_id.isin(ag.agent_id)).sum()), ""),
        ("Every day has all 24 half hours staffed for phone and chat",
         int((s.groupby("date").size() != 2 * INTERVALS).sum() + (~a.interval.isin(s.interval)).sum()), ""),
        ("No missing days, and every file ends on the same day",
         sum(gaps(d) for d in (a.date, s.date, e.date, r.date)) + len({d.max() for d in (a.date, s.date, e.date, r.date)}) - 1, ""),
        ("Contacts add up: answered + abandoned = offered, answered in 30 s <= answered, nothing negative",
         int((a.answered + a.abandoned != a.offered).sum() + (a.answered_30s > a.answered).sum()
             + (a[["offered", "answered", "abandoned", "answered_30s", "handle_sec", "wait_sec"]] < 0).any(axis=1).sum()), ""),
        ("Handle time per answered contact is between 1 and 30 minutes",
         int(((a.answered > 0) & ~(a.handle_sec / a.answered.where(a.answered > 0)).between(60, 1800)).sum()
             + ((a.answered == 0) & (a.handle_sec > 0)).sum()), ""),
        ("Agents on the queue are between 1 and the number scheduled",
         int((s.available_agents < 1).sum() + (s.available_agents > s.scheduled_agents).sum()), ""),
        ("Phone and chat contacts tie out between the ACD and the contact reason export", int((tie.offered != tie.contacts).sum()), ""),
        ("Surveys and resolutions never exceed contacts (satisfied <= surveys <= contacts)",
         int((r.surveys > r.contacts).sum() + (r.satisfied > r.surveys).sum() + (r.resolved_first_contact > r.contacts).sum()
             + (r[["contacts", "surveys", "satisfied", "resolved_first_contact"]] < 0).any(axis=1).sum()), ""),
        ("Email backlog rolls forward: yesterday + received - responded = today, 24-hour replies <= received",
         int(roll.sum() + (e.responded_24h > e.received).sum() + (e.responded_24h > e.responded).sum() + (e.backlog_end < 0).sum()), ""),
        ("Adherence: every agent every week, no week skipped, adherent minutes <= scheduled",
         int((weeks != len(ag)).sum() + weeks.index.to_series().diff().dt.days.gt(7).sum() + (ad.adherent_min > ad.scheduled_min).sum()), ""),
    ]
    return checks


def report(checks):
    for name, bad, detail in checks:
        print(f"  {'PASS' if bad == 0 else 'FAIL'}  {name}" + (f"  ({bad} rows) {detail}" if bad else ""))
    return all(bad == 0 for _, bad, _ in checks)


if __name__ == "__main__":
    raise SystemExit(0 if report(run_checks()) else 1)
