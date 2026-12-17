"""Build two years of customer care data for a fictional outdoor brand group.

Three brands (Larchwood apparel, Tidepool sandals, Scree packs) share one customer care team that
answers phone, chat and email. Writes CSVs to data/ that look like the exports a real contact center
gives an analyst: ACD interval stats, the staffing schedule, email queue, contact reasons + surveys,
agent adherence, and warranty claims with the units sold they come from.

Fixed seed: anyone who runs this gets the same numbers. update_data.py imports the per-day pieces
below to add new weeks after Nov 30, 2026.
"""
import math
import numpy as np
import pandas as pd
from pathlib import Path
from erlang import erlang_c, service_level, agents_needed

OUT = Path(__file__).parent / "data"
START = pd.Timestamp("2024-12-01")
days = pd.date_range(START, "2026-11-30", freq="D")
INTERVALS = [f"{h:02d}:{m:02d}" for h in range(8, 20) for m in (0, 30)]  # 8:00-20:00 Central, 30 min

BRANDS = {  # base contacts/day at the start, monthly seasonality Jan..Dec
    "Larchwood": (600, [1.3, 1.0, .8, .8, .7, .6, .6, .7, .9, 1.1, 1.5, 1.8]),
    "Tidepool":  (380, [.6, .6, .8, 1.1, 1.4, 1.6, 1.5, 1.2, .9, .7, .8, 1.0]),
    "Scree":     (280, [.7, .7, .9, 1.0, 1.2, 1.4, 1.4, 1.2, 1.0, .9, 1.2, 1.4]),
}
MIX = {"phone": .42, "chat": .34, "email": .24}
DOW = np.array([1.28, 1.12, 1.0, .96, .9, .52, .45])  # Mon..Sun
GROWTH = 0.14  # eCommerce grows ~14%/yr; the staffing plan doesn't know that
AHT = {"phone": 400, "chat": 290}  # seconds of agent time per contact (chat already net of 2 at once)
PATIENCE = {"phone": 300, "chat": 420}  # average seconds before a customer gives up


def intraday(channel):
    """Share of the day's contacts in each half hour: a morning peak, a lunch dip, an afternoon hump."""
    x = np.arange(len(INTERVALS)) / 2 + 8
    morning = .8 * np.exp(-((x - 10.5) / 1.6) ** 2)
    afternoon = .6 * np.exp(-((x - 14.5) / 2.0) ** 2)
    evening = .25 if channel == "phone" else .45  # chat stays busier after work
    w = morning + afternoon + evening * np.exp(-((x - 18.5) / 1.5) ** 2) + .55
    return w / w.sum()


def black_friday(year):
    nov1 = pd.Timestamp(year, 11, 1)
    return nov1 + pd.Timedelta(days=(3 - nov1.dayofweek) % 7 + 22)  # 4th Thursday + 1


def events(d):
    """Multipliers for days that break the pattern."""
    f = 1.0
    bf = black_friday(d.year)
    if bf <= d <= bf + pd.Timedelta(days=10):
        f *= 2.1  # Black Friday through Cyber week
    if d.month == 12 and 10 <= d.day <= 22:
        f *= 1.35  # last shipping days before Christmas
    if d.month == 1 and d.day <= 14:
        f *= 1.4  # holiday returns
    if pd.Timestamp("2025-12-08") <= d <= pd.Timestamp("2025-12-19"):
        f *= 1.3  # carrier delay: "where is my order?" spike
    return f


ISHARE = {ch: intraday(ch) for ch in ("phone", "chat")}
REASONS = {  # share, first-contact-resolution rate, satisfaction rate
    "Order status": (.30, .90, .86), "Returns & exchanges": (.22, .74, .80), "Product question": (.16, .93, .92),
    "Warranty claim": (.10, .52, .70), "Order change or cancel": (.09, .81, .84), "Promo & pricing": (.07, .85, .82),
    "Website & account": (.06, .78, .80),
}
CH_CSAT = {"phone": 0, "chat": .03, "email": -.08}
AGENTS = pd.DataFrame([(f"A{i:03d}", "phone" if i <= 22 else "chat") for i in range(1, 37)], columns=["agent_id", "team"])
LOW_ADHERENCE = {"A004", "A011", "A017", "A029"}  # a few agents drift off schedule
ACD_COLS = ["date", "interval", "brand", "channel", "offered", "answered", "abandoned", "answered_30s", "handle_sec", "wait_sec"]
STAFF_COLS = ["date", "interval", "channel", "scheduled_agents", "available_agents"]
EMAIL_COLS = ["date", "received", "responded", "responded_24h", "backlog_end"]
REASON_COLS = ["date", "brand", "channel", "reason", "contacts", "resolved_first_contact", "surveys", "satisfied"]
ADH_COLS = ["week", "agent_id", "scheduled_min", "adherent_min"]


def daily_contacts(d, rng):
    """Contacts that arrive on day d, per brand x channel."""
    years = (d - START).days / 365
    rows = []
    for b, (base, season) in BRANDS.items():
        mean = base * season[d.month - 1] * DOW[d.dayofweek] * (1 + GROWTH) ** years * events(d)
        for ch, share in MIX.items():
            rows.append((d, b, ch, rng.poisson(mean * share * rng.lognormal(0, .06))))
    return rows


def scheduled(plan_agents, d):
    """The roster for day d: the planner's flat number, +30% in Black Friday week, 60% on weekends."""
    bf = black_friday(d.year)
    sched = plan_agents * (1.3 if bf <= d <= bf + pd.Timedelta(days=6) else 1)
    return max(2, round(sched * (.6 if d.dayofweek >= 5 else 1)))


def simulate_intervals(d, ch, g, sched, rng):
    """One day of one channel's queue, half hour by half hour. g = that day's contacts per brand."""
    acd, staff = [], []
    split = {r.brand: rng.multinomial(r.contacts, ISHARE[ch]) for r in g.itertuples()}
    for i, t in enumerate(INTERVALS):
        avail = max(1, round(sched * rng.normal(.90, .03)))  # adherence: agents actually on queue
        offered = sum(v[i] for v in split.values())
        a = offered * AHT[ch] / 1800  # traffic in Erlangs
        if avail > a:
            pw = erlang_c(avail, a)
            sl = service_level(avail, a, AHT[ch], 30)
            wait = min(600, AHT[ch] / (avail - a))  # average wait for those who wait
            ab = pw * (1 - math.exp(-wait / PATIENCE[ch]))
            asa = pw * wait
        else:  # queue can't keep up
            sl, ab, asa = .08, min(.35, .15 + .05 * (a - avail)), 420
        staff.append((d, t, ch, sched, avail))
        for b, v in split.items():
            n = int(v[i])
            if n == 0:
                continue
            abandoned = rng.binomial(n, min(ab, .6))
            answered = n - abandoned
            fast = min(answered, rng.binomial(n, sl))
            handle = int(answered * AHT[ch] * rng.lognormal(0, .08) * {"Larchwood": 1, "Tidepool": .92, "Scree": 1.1}[b])
            acd.append((d, t, b, ch, n, answered, abandoned, fast, handle, int(answered * asa)))
    return acd, staff


def email_day(d, rec, backlog, cap_base, rng):
    """One day of the email queue: capacity vs backlog + new mail. Returns the row and the new backlog."""
    cap = int(cap_base * (.7 if d.dayofweek >= 5 else 1.14) * rng.normal(1, .05))
    work = backlog + rec
    done = min(work, cap)
    in24 = int(min(done, rec) * min(1, cap / max(work, 1)) ** 1.5)  # a big backlog pushes new mail past 24h
    backlog = work - done
    return (d, rec, done, in24, backlog), backlog


def reason_rows(d, brand, channel, contacts, sl, rng):
    """Split one day's contacts into reasons, with first contact resolution and surveys."""
    sh = np.array([v[0] for v in REASONS.values()])
    if events(d) > 1.2 and d.month in (11, 12):
        sh[0] *= 1.6  # "where is my order" swells with peak shipping
    if d.month == 1 and d.day <= 14:
        sh[1] *= 2.0
    counts = rng.multinomial(contacts, sh / sh.sum())
    rows = []
    for (reason, (_, fcr, sat)), n in zip(REASONS.items(), counts):
        if n == 0:
            continue
        surveys = rng.binomial(n, .12)
        p = sat + CH_CSAT[channel] - .45 * max(0, .80 - sl)  # long waits sour the survey
        rows.append((d, brand, channel, reason, n, rng.binomial(n, fcr), surveys,
                     rng.binomial(surveys, min(.98, max(.2, p)))))
    return rows


def adherence_week(w, rng):
    rows = []
    for a in AGENTS.agent_id:
        sch = int(rng.choice([2400, 2400, 2400, 1920]))  # minutes on schedule that week
        mu = .84 if a in LOW_ADHERENCE else .925
        rows.append((w, a, sch, int(sch * min(.99, rng.normal(mu, .02)))))
    return rows


def main():
    rng = np.random.default_rng(7)
    OUT.mkdir(exist_ok=True)
    rows = [r for d in days for r in daily_contacts(d, rng)]
    daily = pd.DataFrame(rows, columns=["date", "brand", "channel", "contacts"])


    # ---------- the staffing plan (the thing this analysis will fix) ----------
    # Planner's rule: take last year's average contacts per half hour for the month (no growth),
    # staff it with Erlang C at 80/30, and roster the SAME number of agents every half hour.
    # Weekends get 60%. Black Friday week gets +30%. This misses the intraday curve and growth.
    wk = daily[daily.date.dt.dayofweek < 5]
    flat = wk.groupby([wk.date.dt.month, "channel"]).contacts.sum() / wk.groupby([wk.date.dt.month, "channel"]).date.nunique()
    plan = {}
    for (m, ch), per_day in flat.items():
        if ch == "email":
            continue
        per_int = per_day / (1 + GROWTH) ** .5 / len(INTERVALS)  # planner's "last year" volume
        plan[(m, ch)] = agents_needed(per_int, AHT[ch], 1800, .80, 30) / .90  # padded for 90% adherence

    # ---------- interval simulation (ACD export) ----------
    acd, staff = [], []
    for (d, ch), g in daily[daily.channel != "email"].groupby(["date", "channel"]):
        a, s = simulate_intervals(d, ch, g, scheduled(plan[(d.month, ch)], d), rng)
        acd += a
        staff += s
    acd = pd.DataFrame(acd, columns=ACD_COLS)
    staff = pd.DataFrame(staff, columns=STAFF_COLS)

    # ---------- email queue (24-hour response goal) ----------
    em = daily[daily.channel == "email"].groupby("date").contacts.sum()
    cap_base = em.groupby(em.index.month).mean() * 1.10  # email team sized to monthly average
    backlog, erows = 0, []
    for d, rec in em.items():
        row, backlog = email_day(d, rec, backlog, cap_base[d.month], rng)
        erows.append(row)
    email = pd.DataFrame(erows, columns=EMAIL_COLS)

    # ---------- contact reasons, first contact resolution, CSAT ----------
    day_sl = acd.groupby(["date", "channel"])[["answered_30s", "offered"]].sum()
    day_sl = (day_sl.answered_30s / day_sl.offered).to_dict()
    rrows = []
    for r in daily.itertuples():
        rrows += reason_rows(r.date, r.brand, r.channel, r.contacts, day_sl.get((r.date, r.channel), .8), rng)
    reasons = pd.DataFrame(rrows, columns=REASON_COLS)

    # ---------- agents and weekly schedule adherence ----------
    adh = [row for w in pd.date_range(days[0], days[-1], freq="W-MON") for row in adherence_week(w, rng)]
    adherence = pd.DataFrame(adh, columns=ADH_COLS)

    # The roster plan and email capacity are planning inputs: update_data.py keeps using them for new weeks.
    roster = pd.DataFrame([(m, ch, v) for (m, ch), v in sorted(plan.items())] + [(m, "email", v) for m, v in cap_base.items()],
                          columns=["month", "channel", "capacity"])

    # ---------- products, units sold, warranty claims ----------
    P = [  # sku, brand, product, category, price, unit cost, base units/day, claim rate, main defects
        ("LW-01", "Larchwood", "Merino Zip Hoodie", "Tops", 165, 58, 22, .011, ["Zipper failure", "Seam split", "Pilling"]),
        ("LW-02", "Larchwood", "Down Parka", "Jackets", 299, 112, 9, .014, ["Baffle leak", "Zipper failure", "Seam split"]),
        ("LW-03", "Larchwood", "Rain Shell", "Jackets", 189, 64, 14, .012, ["Seam tape peel", "Zipper failure", "Leak"]),
        ("LW-04", "Larchwood", "Merino Crew", "Tops", 95, 31, 30, .006, ["Hole", "Pilling", "Seam split"]),
        ("LW-05", "Larchwood", "Fleece Vest", "Tops", 110, 36, 16, .005, ["Zipper failure", "Pilling", "Seam split"]),
        ("LW-06", "Larchwood", "Trail Pant", "Bottoms", 120, 40, 18, .008, ["Seam split", "Snap failure", "Hole"]),
        ("TP-01", "Tidepool", "Classic Sandal", "Sandals", 75, 22, 40, .009, ["Strap tear", "Sole separation", "Buckle break"]),
        ("TP-02", "Tidepool", "Hike Sandal", "Sandals", 110, 34, 22, .010, ["Sole separation", "Strap tear", "Buckle break"]),
        ("TP-03", "Tidepool", "Water Shoe", "Shoes", 95, 30, 15, .012, ["Sole separation", "Upper tear", "Lace eyelet"]),
        ("TP-04", "Tidepool", "Recovery Slide", "Sandals", 55, 15, 25, .004, ["Footbed crack", "Strap tear", "Sole separation"]),
        ("TP-05", "Tidepool", "Kids Sandal", "Sandals", 45, 13, 18, .007, ["Strap tear", "Buckle break", "Sole separation"]),
        ("TP-06", "Tidepool", "Camp Clog", "Shoes", 85, 26, 10, .006, ["Footbed crack", "Upper tear", "Sole separation"]),
        ("SC-01", "Scree", "Daypack 24L", "Packs", 119, 41, 14, .009, ["Zipper failure", "Strap seam", "Buckle break"]),
        ("SC-02", "Scree", "Summit Pack 32L", "Packs", 179, 63, 9, .016, ["Strap seam", "Zipper failure", "Frame sheet"]),
        ("SC-03", "Scree", "Hip Pack", "Packs", 49, 16, 20, .005, ["Zipper failure", "Buckle break", "Strap seam"]),
        ("SC-04", "Scree", "Duffel 60L", "Bags", 149, 52, 7, .007, ["Zipper failure", "Handle tear", "Strap seam"]),
        ("SC-05", "Scree", "Travel Pack 40L", "Packs", 229, 81, 5, .011, ["Zipper failure", "Strap seam", "Frame sheet"]),
        ("SC-06", "Scree", "Sling Pack", "Packs", 69, 22, 13, .006, ["Buckle break", "Zipper failure", "Strap seam"]),
    ]
    products = pd.DataFrame([p[:7] for p in P], columns=["sku", "brand", "product", "category", "price", "unit_cost", "_base"])
    months = pd.period_range("2024-12", "2026-11", freq="M")
    units, claims = [], []
    end = days[-1]
    for sku, b, name, cat, price, cost, base, rate, defects in P:
        season = BRANDS[b][1]
        for m in months:
            start = m.to_timestamp()
            n = int(rng.poisson(base * season[m.month - 1] * m.days_in_month * (1 + GROWTH) ** ((start - days[0]).days / 365)))
            units.append((str(m), sku, n))
            r, w = rate, [.5, .3, .2]
            if sku == "LW-01" and m >= pd.Period("2025-04", "M"):
                r, w = .041, [.82, .1, .08]  # new zipper supplier from April 2025: the planted quality issue
            k = rng.binomial(n, r)
            for _ in range(k):
                sold = start + pd.Timedelta(days=int(rng.integers(0, m.days_in_month)))
                opened = sold + pd.Timedelta(days=int(rng.gamma(2.0, 55)))  # most claims within a year of purchase
                if opened > end:
                    continue
                defect = rng.choice(defects, p=w)
                res = rng.choice(["Replace", "Repair", "Refund", "Denied"], p=[.55, .2, .15, .1])
                c = {"Replace": cost + 14, "Repair": 28, "Refund": price, "Denied": 0}[res]
                close = opened + pd.Timedelta(days=int(rng.gamma(2.5, 3.2 if res != "Repair" else 7)))
                claims.append((sku, str(m), opened, defect, res, round(c, 2), close if close <= end else pd.NaT))
    claims = pd.DataFrame(claims, columns=["sku", "sold_month", "opened", "defect", "resolution", "cost", "closed"])
    claims = claims.sort_values("opened").reset_index(drop=True)
    claims.insert(0, "claim_id", [f"W{i + 1:06d}" for i in range(len(claims))])

    for name, df in {"acd_intervals": acd, "staffing": staff, "email_daily": email, "contact_reasons": reasons,
                     "agents": AGENTS, "roster_plan": roster, "adherence_weekly": adherence, "warranty_claims": claims,
                     "products": products.drop(columns="_base"),
                     "units_sold": pd.DataFrame(units, columns=["month", "sku", "units"])}.items():
        df.to_csv(OUT / f"{name}.csv", index=False, date_format="%Y-%m-%d")
    for f in ("forecast_log", "run_log", "next_week_plan"):  # a rebuild starts the weekly history over
        (OUT / f"{f}.csv").unlink(missing_ok=True)
    print(f"{acd.offered.sum():,} phone+chat contacts, {email.received.sum():,} emails, {len(claims):,} warranty claims -> {OUT}")


if __name__ == "__main__":
    main()
