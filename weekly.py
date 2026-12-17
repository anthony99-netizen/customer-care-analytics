"""The weekly part of the analysis, on all the data (the case study in analyze.py stays frozen at Nov 30, 2026).

Every run:
  1. Logs next week's daily forecast in data/forecast_log.csv, and fills in the actuals of past forecasts,
     so each week's forecast gets scored once the week is over (WAPE and bias, vs a same-weekday-last-week baseline).
  2. Builds last week's scorecard: volume vs the week before and the same week last year, service level,
     abandons, handle time, email, CSAT, the worst half hours and agents under the adherence goal.
  3. Staffs next week: forecast -> half hours -> Erlang C -> hours needed vs the current roster
     (data/next_week_plan.csv has every half hour).
  4. Writes the Monday recap (docs/weekly_recap.md) and adds a row to data/run_log.csv.
Called by analyze.py.
"""
import numpy as np
import pandas as pd
from erlang import agents_needed
from generate_data import scheduled

BACKFILL_WEEKS = 13  # the first run scores the last 13 weeks as a backtest, so the accuracy chart isn't empty


def week_stats(t, start, end):
    """Scorecard numbers for the days start..end (inclusive), all channels."""
    a = t["acd_intervals"].query("@start <= date <= @end")
    r = t["contact_reasons"].query("@start <= date <= @end")
    e = t["email_daily"].query("@start <= date <= @end")
    out = dict(contacts=int(r.contacts.sum()))
    for ch, g in a.groupby("channel"):
        out[ch] = dict(offered=int(g.offered.sum()), sl=round(g.answered_30s.sum() / g.offered.sum(), 3),
                       abandon=round(g.abandoned.sum() / g.offered.sum(), 3), asa=round(g.wait_sec.sum() / g.answered.sum()),
                       aht=round(g.handle_sec.sum() / g.answered.sum()))
    out["email"] = dict(offered=int(e.received.sum()), within_24h=round(e.responded_24h.sum() / e.received.sum(), 3),
                        backlog=int(e.backlog_end.iloc[-1]) if len(e) else None)
    out["csat"] = round(r.satisfied.sum() / r.surveys.sum(), 3)
    out["fcr"] = round(r.resolved_first_contact.sum() / r.contacts.sum(), 3)
    return out


def run(root, tables, acd, dc, fc7, aht_all, checks, target, t, adherence):
    t_ = {k: v.copy() for k, v in tables.items()}
    for n in ("acd_intervals", "staffing", "email_daily", "contact_reasons"):
        t_[n]["date"] = pd.to_datetime(t_[n]["date"])
    t_["adherence_weekly"]["week"] = pd.to_datetime(t_["adherence_weekly"]["week"])
    last = dc.index.max()
    wk_end = last - pd.Timedelta(days=(last.dayofweek + 1) % 7)   # last Sunday in the data
    wk_start = wk_end - pd.Timedelta(days=6)
    day = pd.Timedelta(days=1)

    # ---------- 1. Forecast log ----------
    path = root / "data" / "forecast_log.csv"
    log = pd.read_csv(path, parse_dates=["made_on", "date"]) if path.exists() else None
    origins = [(last, "live")]
    if log is None:
        # Backtest only weeks that are already over, so no day gets two forecasts.
        origins += [(o, "backtest") for o in (wk_end - pd.Timedelta(days=7 * k) for k in range(BACKFILL_WEEKS + 1))
                    if o + pd.Timedelta(days=7) <= last][:BACKFILL_WEEKS]
        log = pd.DataFrame(columns=["made_on", "date", "channel", "forecast", "actual", "source"])
    new = []
    for o, src in origins:
        if (log.made_on == o).any():
            continue  # a forecast is logged once and never changed: that's what makes the score honest
        f = fc7(o)
        new += [dict(made_on=o, date=d, channel=c, forecast=round(float(f.loc[d, c])), source=src) for d in f.index for c in f.columns]
    log = pd.concat([log, pd.DataFrame(new)]) if new else log
    log["made_on"], log["date"] = pd.to_datetime(log.made_on), pd.to_datetime(log.date)
    act = dc.stack().rename("a")
    log["actual"] = [act.get((d, c)) for d, c in zip(log.date, log.channel)]
    log["actual"] = log.actual.astype("Int64")
    log["naive"] = [act.get((d - pd.Timedelta(days=7), c)) for d, c in zip(log.date, log.channel)]
    log = log.sort_values(["made_on", "date", "channel"]).reset_index(drop=True)
    log.drop(columns="naive").to_csv(path, index=False, date_format="%Y-%m-%d")

    # Score each 7-day forecast once all 7 days have happened.
    done = log.groupby("made_on").date.transform("max") <= last
    sc = log[done].astype({"actual": float, "naive": float})
    acc = []
    for (o, src), g in sc.groupby(["made_on", "source"]):
        row = dict(made_on=str(o.date()), week=str((o + day).date()), source=src)
        for ch, h in [("all", g), *g.groupby("channel")]:
            row[f"wape_{ch}"] = round(float((h.forecast - h.actual).abs().sum() / h.actual.sum()), 3)
            row[f"bias_{ch}"] = round(float((h.forecast - h.actual).sum() / h.actual.sum()), 3)
        row["naive_wape_all"] = round(float((g.naive - g.actual).abs().sum() / g.actual.sum()), 3)
        acc.append(row)
    acc = pd.DataFrame(acc)
    recent = sc[sc.made_on.isin(sc.made_on.drop_duplicates().nlargest(8))]
    acc8 = dict(wape=round(float((recent.forecast - recent.actual).abs().sum() / recent.actual.sum()), 3),
                naive=round(float((recent.naive - recent.actual).abs().sum() / recent.actual.sum()), 3),
                bias=round(float((recent.forecast - recent.actual).sum() / recent.actual.sum()), 3), weeks=int(recent.made_on.nunique()))
    last_acc = acc.iloc[-1].to_dict() if len(acc) else None

    # ---------- 2. Last week's scorecard ----------
    now = week_stats(t_, wk_start, wk_end)
    prev = week_stats(t_, wk_start - pd.Timedelta(days=7), wk_end - pd.Timedelta(days=7))
    ly = week_stats(t_, wk_start - pd.Timedelta(days=364), wk_end - pd.Timedelta(days=364))  # 364 days: same weekdays
    a = t_["acd_intervals"].query("@wk_start <= date <= @wk_end and channel == 'phone'").groupby("interval")[["offered", "answered_30s"]].sum()
    a["sl"] = (a.answered_30s / a.offered).round(3)
    worst = a.nsmallest(3, "sl").reset_index()[["interval", "offered", "sl"]].to_dict("records")
    ad = t_["adherence_weekly"].merge(t_["agents"], on="agent_id")
    ad = ad[ad.week > wk_end - pd.Timedelta(days=28)].groupby(["agent_id", "team"])[["adherent_min", "scheduled_min"]].sum()
    ad = (ad.adherent_min / ad.scheduled_min).round(3).rename("adherence").reset_index()
    low = ad[ad.adherence < adherence].sort_values("adherence").to_dict("records")

    # ---------- 3. Next week's staffing ----------
    nxt = log[log.made_on == last]
    plan = pd.read_csv(root / "data" / "roster_plan.csv").set_index(["month", "channel"]).capacity
    a8 = acd[acd.date > last - pd.Timedelta(days=56)]
    aht = (a8.groupby("channel").handle_sec.sum() / a8.groupby("channel").answered.sum()).round()
    shape = a8.assign(weekday=a8.date.dt.dayofweek).groupby(["channel", "weekday", "interval"]).offered.sum()
    shape = shape / shape.groupby(level=[0, 1]).transform("sum")
    days, halves = [], []
    for r in nxt.itertuples():
        sh = shape[r.channel][r.date.dayofweek]
        roster = scheduled(plan[(r.date.month, r.channel)], r.date)
        need = []
        for iv, s in sh.items():
            req = agents_needed(r.forecast * s, aht[r.channel], 1800, target, t)
            need.append(int(np.ceil(req / adherence)))
            halves.append(dict(date=str(r.date.date()), interval=iv, channel=r.channel, forecast=round(r.forecast * s, 1),
                               agents_needed=req, schedule_needed=need[-1], roster=roster))
        days.append(dict(date=str(r.date.date()), day=r.date.strftime("%a"), channel=r.channel, forecast=int(r.forecast),
                         need_hours=sum(need) / 2, roster_hours=roster * len(need) / 2, need_peak=max(need), roster=roster))
    nd = pd.DataFrame(days)
    pd.DataFrame(halves).to_csv(root / "data" / "next_week_plan.csv", index=False)  # every half hour, for Power BI
    nsum = nd.groupby("channel")[["forecast", "need_hours", "roster_hours"]].sum()

    # ---------- 4. Recap + run log ----------
    chg = lambda x, y: f"{x / y - 1:+.0%}" if y else "n/a"
    pct = lambda x: f"{x:.0%}"
    lines = [
        f"# Customer care weekly recap: {wk_start:%b %-d} to {wk_end:%b %-d, %Y}",
        "",
        f"Data checks: {sum(b == 0 for _, b, _ in checks)} of {len(checks)} passed. Data through {last:%a %b %-d, %Y}.",
        "",
        "## Last week",
        "",
        f"- **{now['contacts']:,} contacts**, {chg(now['contacts'], prev['contacts'])} vs the week before and "
        f"{chg(now['contacts'], ly['contacts'])} vs the same week last year.",
        f"- **Phone answered in 30 seconds: {pct(now['phone']['sl'])}** (goal {pct(target)}, week before {pct(prev['phone']['sl'])}, "
        f"last year {pct(ly['phone']['sl'])}). {pct(now['phone']['abandon'])} hung up before an agent answered.",
        f"- **Chat answered in 30 seconds: {pct(now['chat']['sl'])}** (week before {pct(prev['chat']['sl'])}). "
        f"Email answered within 24 hours: {pct(now['email']['within_24h'])}, with {now['email']['backlog']:,} emails waiting at the end of the week.",
        f"- Satisfaction (CSAT) {pct(now['csat'])}, resolved on the first contact {pct(now['fcr'])}. "
        f"Handle time: phone {now['phone']['aht'] / 60:.1f} min, chat {now['chat']['aht'] / 60:.1f} min.",
        "- Worst phone half hours: " + ", ".join(f"{w['interval']} ({pct(w['sl'])} in 30 s, {w['offered']:,} calls)" for w in worst) + ".",
        f"- Agents under the {pct(adherence)} adherence goal over the last 4 weeks: "
        + (", ".join(f"{x['agent_id']} ({pct(x['adherence'])})" for x in low) if low else "none") + ".",
        "",
        "## Forecast accuracy",
        "",
    ]
    if last_acc:
        lines += [f"- Week of {pd.Timestamp(last_acc['week']):%b %-d}: forecast missed by {pct(last_acc['wape_all'])} (WAPE), "
                  f"bias {last_acc['bias_all']:+.1%} (above 0 = forecast ran high). "
                  f"Same-weekday-last-week would have missed by {pct(last_acc['naive_wape_all'])}."
                  + (" (Backtest week: scored on history, before weekly logging started.)" if last_acc["source"] == "backtest" else "")]
    lines += [f"- Last {acc8['weeks']} weeks: WAPE {acc8['wape']:.1%} vs {acc8['naive']:.1%} for the simple baseline, bias {acc8['bias']:+.1%}.", ""]
    lines += ["## Next week", "", f"Forecast for {nxt.date.min():%b %-d} to {nxt.date.max():%b %-d}, staffed with Erlang C at "
              f"{pct(target)} in {t} seconds and a {pct(adherence)} adherence allowance:", "",
              "| Channel | Contacts forecast | Agent hours needed | Hours on the roster | Gap |", "|---|---|---|---|---|"]
    for ch, r in nsum.iterrows():
        lines.append(f"| {ch.title()} | {int(r.forecast):,} | {r.need_hours:,.0f} | {r.roster_hours:,.0f} | {r.need_hours - r.roster_hours:+,.0f} |")
    gap = nsum.need_hours.sum() - nsum.roster_hours.sum()
    busiest = nd.groupby(["date", "day"]).need_hours.sum().idxmax()
    lines += ["", f"The roster is {abs(gap):,.0f} agent hours {'short' if gap > 0 else 'over'} for phone and chat "
              f"(about {abs(gap) / 8:.0f} eight-hour shifts). Busiest day: {busiest[1]} {pd.Timestamp(busiest[0]):%b %-d}.", ""]
    (root / "docs" / "weekly_recap.md").write_text("\n".join(lines))

    log_path = root / "data" / "run_log.csv"
    row = dict(data_through=str(last.date()), checks_passed=f"{sum(b == 0 for _, b, _ in checks)}/{len(checks)}",
               week_start=str(wk_start.date()), contacts_week=now["contacts"], phone_sl=now["phone"]["sl"], chat_sl=now["chat"]["sl"],
               phone_abandon=now["phone"]["abandon"], email_24h=now["email"]["within_24h"], csat=now["csat"],
               forecast_wape_8w=acc8["wape"], next_week_hours_needed=round(nsum.need_hours.sum()),
               next_week_hours_rostered=round(nsum.roster_hours.sum()))
    rl = pd.read_csv(log_path, dtype=str) if log_path.exists() else pd.DataFrame(columns=list(row))
    rl = pd.concat([rl[rl.data_through != row["data_through"]], pd.DataFrame([row]).astype(str)]).sort_values("data_through")
    rl.to_csv(log_path, index=False)

    assert len(nxt) == 14 and (nd.need_peak >= 1).all(), "next week needs 7 days x phone + chat"
    assert not log.duplicated(["made_on", "date", "channel"]).any()
    print("\n".join(lines))
    return dict(week_start=str(wk_start.date()), week_end=str(wk_end.date()), now=now, prev=prev, ly=ly, worst=worst, low=low,
                accuracy=acc.to_dict("records"), acc8=acc8, next=nd.to_dict("records"), recap=lines,
                checks=[dict(name=n, ok=b == 0) for n, b, _ in checks], run_log=rl.to_dict("records"))
