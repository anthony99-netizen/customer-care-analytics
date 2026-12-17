"""Check the data, run the SQL, forecast contacts, size staffing with Erlang C, and build the dashboard.

Two parts:
  1. The case study, frozen at Nov 30, 2026 (the numbers in the README and on the resume).
  2. The weekly section (weekly.py), live: last week's scorecard, forecast accuracy, next week's staffing.

Run:  python run.py   (or python analyze.py after update_data.py)
Out:  docs/index.html (dashboard), docs/weekly_recap.md, data/next_week_staffing.csv (Cyber week, feeds the Excel
      calculator), data/forecast_log.csv and data/run_log.csv
"""
import json, re, sqlite3
from pathlib import Path
import numpy as np
import pandas as pd
from erlang import agents_needed, service_level
from checks import run_checks, report, COLUMNS
import weekly

ROOT = Path(__file__).parent
TARGET, T = 0.80, 30          # 80% of contacts answered in 30 seconds
ADHERENCE = 0.90              # share of scheduled time agents are actually on the queue
STUDY_END = "2026-11-30"      # the case study stays on the data it was written from; weekly.py uses everything

checks = run_checks()
if not report(checks):
    raise SystemExit("A data check failed: nothing was analyzed or published. See the FAIL lines above.")

tables = {n: pd.read_csv(ROOT / "data" / f"{n}.csv") for n in [*COLUMNS, "units_sold", "warranty_claims"]}
db = sqlite3.connect(":memory:")
for n, df in tables.items():
    col = "week" if n == "adherence_weekly" else "date"
    (df[df[col] <= STUDY_END] if col in df else df).to_sql(n, db, index=False)
sql = (ROOT / "analysis.sql").read_text()
q = {m[0]: pd.read_sql(m[1], db) for m in re.findall(r"-- name: (\w+)\n(.*?);", sql, re.S)}

acd = pd.read_sql("SELECT * FROM acd_intervals", db, parse_dates=["date"])
staff = pd.read_sql("SELECT * FROM staffing", db, parse_dates=["date"])
last = acd.date.max()
aht = (acd.groupby("channel").handle_sec.sum() / acd.groupby("channel").answered.sum()).round()

# ---------------- 1. Staffing: what the queue needed vs what it had ----------------
# Window: the 8 weeks before Black Friday 2026 (normal operations, recent volume).
win = (acd.date >= "2026-09-28") & (acd.date <= "2026-11-22")
iv = acd[win].groupby(["date", "interval", "channel"]).offered.sum().reset_index()
iv = iv.merge(staff, on=["date", "interval", "channel"])
iv["required"] = [agents_needed(o, aht[c], 1800, TARGET, T) for o, c in zip(iv.offered, iv.channel)]
iv["traffic"] = iv.offered * iv.channel.map(aht) / 1800
iv["sl_now"] = [service_level(n, a, aht[c], T) for n, a, c in zip(iv.available_agents, iv.traffic, iv.channel)]


def reallocate(g):
    """Same agent-hours that day, spread in proportion to need (largest remainder rounding)."""
    total = g.available_agents.sum()
    raw = (total * g.required / g.required.sum()).to_numpy()
    alloc = np.floor(raw).astype(int)
    alloc[np.argsort(-(raw - alloc))[: total - alloc.sum()]] += 1
    return pd.Series(alloc, index=g.index)


iv["realloc"] = iv.groupby(["date", "channel"], group_keys=False).apply(reallocate)
iv["sl_realloc"] = [service_level(n, a, aht[c], T) for n, a, c in zip(iv.realloc, iv.traffic, iv.channel)]
assert (iv.groupby(["date", "channel"]).realloc.sum() == iv.groupby(["date", "channel"]).available_agents.sum()).all()

wsl = lambda g, col: float((g[col] * g.offered).sum() / g.offered.sum())
weeks = iv.date.nunique() / 7
staffing = {}
for ch, g in iv.groupby("channel"):
    hours_have = g.available_agents.sum() / 2 / weeks / ADHERENCE        # scheduled hours per week
    hours_need = g.required.sum() / 2 / weeks / ADHERENCE
    staffing[ch] = dict(sl_now=round(wsl(g, "sl_now"), 3), sl_realloc=round(wsl(g, "sl_realloc"), 3),
                        hours_have=round(hours_have), hours_need=round(hours_need),
                        fte_gap=round((hours_need - hours_have) / 40, 1))
g = iv.assign(weekday=iv.date.dt.dayofweek)
profile = (g.groupby(["channel", "weekday", "interval"])[["required", "available_agents", "realloc"]].mean().round(1)
           .reset_index())

# ---------------- 2. Forecast: daily contacts, same day last year x recent growth ----------------
# WFM teams schedule from a forecast. Model: contacts(day) = contacts(same weekday 52 weeks ago) x growth,
# where growth = the last 8 weeks vs the same 8 weeks a year earlier. Black Friday and Cyber week line up
# because 364 days keeps the weekday. Baseline to beat: "same weekday last week".
dc = acd.groupby(["date", "channel"]).offered.sum().unstack()


def forecast(origin, horizon, base=None, dc=dc):
    base = dc if base is None else base
    hist = dc[dc.index <= origin]
    recent = hist.iloc[-56:].sum()
    year_ago = dc.loc[hist.index[-56] - pd.Timedelta(days=364): hist.index[-1] - pd.Timedelta(days=364)].sum()
    growth = recent / year_ago
    idx = pd.date_range(origin + pd.Timedelta(days=1), periods=horizon)
    return base.reindex(idx - pd.Timedelta(days=364)).set_axis(idx) * growth, growth


# Event log: one-off events must come out of the history before it is used as next year's base,
# or the forecast repeats them. Lift is measured: actual / what the model predicted for those days.
EVENTS = [("Carrier delay", "2025-12-08", "2025-12-19")]
acd_all = tables["acd_intervals"].assign(date=lambda x: pd.to_datetime(x.date))
dc_all = acd_all.groupby(["date", "channel"]).offered.sum().unstack()
clean, clean_all, event_lift = dc.astype(float), dc_all.astype(float), {}
for name, s0, s1 in EVENTS:
    s0, s1 = pd.Timestamp(s0), pd.Timestamp(s1)
    # Same days a year earlier x growth. The data starts Dec 2024, so growth comes from a clean
    # stretch after the event (Feb-Mar 2026 vs Feb-Mar 2025) instead of the 8 weeks before it.
    g = dc.loc["2026-02-01":"2026-03-28"].sum() / dc.loc["2025-02-02":"2025-03-29"].sum()
    pred = dc.loc[s0 - pd.Timedelta(days=364): s1 - pd.Timedelta(days=364)].sum() * g
    lift = dc.loc[s0:s1].sum() / pred
    clean.loc[s0:s1] = dc.loc[s0:s1] / lift
    clean_all.loc[s0:s1] = dc_all.loc[s0:s1] / lift
    event_lift[name] = round(float(lift.mean()), 3)


origin = pd.Timestamp("2026-09-27")
fc, growth = forecast(origin, 63)                                    # 9 weeks: Sep 28 - Nov 29, incl. Black Friday
actual = dc.loc[fc.index]
naive = dc.shift(7).loc[fc.index]
wape = lambda f: float((f - actual).abs().sum().sum() / actual.sum().sum())  # weighted absolute % error
acc = dict(model_wape=round(wape(fc), 3), naive_wape=round(wape(naive), 3), growth={k: round(v, 3) for k, v in growth.items()}, event_lift=event_lift)
fc_series = [dict(date=str(d.date()), channel=c, actual=int(actual.loc[d, c]), forecast=round(fc.loc[d, c]),
                  naive=int(naive.loc[d, c])) for d in fc.index for c in fc.columns]

# Next week (Dec 1-7 2026): daily forecast -> half hours (recent intraday shape) -> agents needed.
nw, _ = forecast(last, 7, clean)
shape = acd[acd.date > last - pd.Timedelta(days=56)].assign(weekday=lambda x: x.date.dt.dayofweek)
shape = shape.groupby(["channel", "weekday", "interval"]).offered.sum()
shape = shape / shape.groupby(level=[0, 1]).transform("sum")
plan_now = staff.assign(weekday=lambda x: x.date.dt.dayofweek)
plan_now = plan_now[(plan_now.date >= "2026-10-26") & (plan_now.date <= "2026-11-22")].groupby(["channel", "weekday"]).scheduled_agents.median()  # today's flat roster
rows = []
for d in nw.index:
    for ch in ("phone", "chat"):
        for t, share in shape[ch][d.dayofweek].items():
            c = round(nw.loc[d, ch] * share, 1)  # rounded as saved, so Excel and Python agree
            req = agents_needed(c, aht[ch], 1800, TARGET, T)
            rows.append(dict(date=str(d.date()), day=d.strftime("%a"), interval=t, channel=ch, forecast=c,
                             aht_sec=int(aht[ch]), required_on_queue=req,
                             schedule_needed=int(np.ceil(req / ADHERENCE)), current_roster=int(plan_now[ch, d.dayofweek])))
nxt = pd.DataFrame(rows)
nxt.to_csv(ROOT / "data" / "next_week_staffing.csv", index=False)

# ---------------- 3. Business cases (assumptions labeled) ----------------
rs, wp = q["reasons"], q["warranty_products"]
wismo = rs[rs.reason == "Order status"].iloc[0]
DEFLECT = 0.25   # assumption: proactive shipping texts/emails remove ~1 in 4 order-status contacts
wismo_saved = int(wismo.contacts * DEFLECT)
wismo_hours = round(wismo_saved * float(aht.mean()) / 3600)
coh = q["warranty_cohort"]
hood = coh[coh.grp == "Merino Zip Hoodie"]
before = hood[hood.month < "2025-04"]
after = hood[hood.month >= "2025-04"]
rate_b = before.claims.sum() / before.units.sum()
rate_a = after.claims.sum() / after.units.sum()
lw = wp[wp.sku == "LW-01"].iloc[0]
cost_per_claim = lw.cost / lw.claims
units_12m = int(pd.read_sql("SELECT SUM(units) u FROM units_sold WHERE sku='LW-01' AND month > '2025-11'", db).u[0])
hoodie_excess = round((rate_a - rate_b) * units_12m * cost_per_claim)
csl = q["csat_by_sl"]
adh = q["adherence"]

# ---------------- Self-checks: if one fails, a query or formula is wrong ----------------
mk = q["monthly_kpis"]
assert mk.offered.sum() == acd.offered.sum(), "monthly totals must equal all contacts"
assert q["daily_volume"].contacts.sum() == pd.read_sql("SELECT SUM(contacts) c FROM contact_reasons", db).c[0]
assert abs(rs.share.sum() - 1) < 0.01, "reason shares must add to 100%"
assert (iv.required >= 1).all() and (iv.sl_realloc.between(0, 1)).all()
assert len(nxt) == 7 * 2 * 24 and (nxt.schedule_needed >= nxt.required_on_queue).all()
assert rate_a > rate_b, "the hoodie cohort change should show up"
assert acc["model_wape"] < acc["naive_wape"], "forecast must beat the naive baseline"

yr = mk[mk.month > "2025-11"]
yr0 = mk[(mk.month > "2024-11") & (mk.month <= "2025-11")]
roll = lambda m, c: dict(sl=round(float((m.service_level * m.offered).sum() / m.offered.sum()), 3),
                         ab=round(float((m.abandon_rate * m.offered).sum() / m.offered.sum()), 3))
kpi = dict(
    contacts_12m=int(q["daily_volume"].query("date > '2025-11-30'").contacts.sum()),
    contacts_prev=int(q["daily_volume"].query("date <= '2025-11-30'").contacts.sum()),
    phone=roll(yr[yr.channel == "phone"], 0), phone_prev=roll(yr0[yr0.channel == "phone"], 0),
    chat=roll(yr[yr.channel == "chat"], 0),
    csat=round(float(q["brand_kpis"].eval("csat * contacts").sum() / q["brand_kpis"].contacts.sum()), 3),
    email_24h=round(float(q["email_monthly"].query("month > '2025-11'").eval("within_24h * received").sum()
                          / q["email_monthly"].query("month > '2025-11'").received.sum()), 3),
    wismo_share=float(wismo.share), wismo_contacts=int(wismo.contacts), wismo_saved=wismo_saved, wismo_hours=wismo_hours,
    hoodie_rate_before=round(rate_b * 100, 2), hoodie_rate_after=round(rate_a * 100, 2), hoodie_excess=int(hoodie_excess),
    hoodie_units_12m=units_12m, warranty_cost=int(wp.cost.sum()),
    csat_low=float(csl.csat.iloc[0]), csat_high=float(csl.csat.iloc[-1]),
    low_adherence=int((adh.adherence < .88).sum()), agents=len(adh), team_adherence=round(float(adh.adherence.mean()), 3),
    aht=aht.to_dict(), deflect=DEFLECT, adherence_goal=ADHERENCE,
    last_date=str(last.date()),
)
data = dict(kpi=kpi, staffing=staffing, accuracy=acc, forecast=fc_series, profile=profile.to_dict("records"),
            next_week=nxt.groupby(["date", "day", "channel"])[["forecast", "schedule_needed", "current_roster"]]
            .agg(forecast=("forecast", "sum"), need_peak=("schedule_needed", "max"), roster=("current_roster", "max"),
                 need_hours=("schedule_needed", "sum"), roster_hours=("current_roster", "sum")).reset_index()
            .assign(need_hours=lambda x: x.need_hours / 2, roster_hours=lambda x: x.roster_hours / 2, forecast=lambda x: x.forecast.round())
            .to_dict("records"),
            **{k: v.to_dict("records") for k, v in q.items()})

# ---------------- Weekly section (live data) ----------------
live = weekly.run(ROOT, tables, acd_all, dc_all, lambda origin: forecast(origin, 7, clean_all, dc_all)[0],
                  aht_all=(acd_all.groupby("channel").handle_sec.sum() / acd_all.groupby("channel").answered.sum()).round(),
                  checks=checks, target=TARGET, t=T, adherence=ADHERENCE)
data["weekly"] = live

(ROOT / "docs").mkdir(exist_ok=True)
html = (ROOT / "dashboard_template.html").read_text().replace("/*DATA*/null", json.dumps(data, default=str))
(ROOT / "docs" / "index.html").write_text(html)

print(f"Phone SL last 12 mo {kpi['phone']['sl']:.1%} (prior year {kpi['phone_prev']['sl']:.1%}); abandon {kpi['phone']['ab']:.1%}")
print("Staffing (8 weeks before Black Friday):", json.dumps(staffing))
print("Forecast accuracy (WAPE):", acc)
print(f"Order-status contacts {wismo.contacts:,} ({wismo.share:.0%}); 25% deflection = {wismo_saved:,} contacts, {wismo_hours:,} agent hours")
print(f"Hoodie claims per 100: {rate_b*100:.2f} -> {rate_a*100:.2f}; excess cost next 12 mo ~${hoodie_excess:,}")
print(q["csat_by_sl"].to_string(index=False))
print(q["brand_kpis"].to_string(index=False))
print(q["reasons"].to_string(index=False))
print(nxt.groupby(["channel"])[["required_on_queue", "schedule_needed", "current_roster"]].sum() / 2)
