# Customer Care Analytics

**Finding:** phone service level at a three-brand outdoor care team fell from **66% to 52%** answered in 30 seconds (goal: 80%) while contacts grew **17%**. The cause is the roster: the same number of agents on every half hour, sized on last year's volume. **Rebalancing the hours the team already has lifts phone to about 67% and chat to 80%**; the rest of the gap is **2.2 FTE**. Along the way: "where is my order?" is 32% of contacts, satisfaction drops 21 points on bad-queue days, and one product's warranty claims tripled after a zipper change.

**[Live dashboard](https://anthony99-netizen.github.io/customer-care-analytics/)** · **[This week's recap](docs/weekly_recap.md)** · **[Excel staffing calculator](excel/staffing_calculator.xlsx)** · **[Power BI report](powerbi/)** · Python (pandas) · SQL (SQLite) · Excel · Power BI (DAX) · GitHub Actions · HTML/SVG

**It runs every week on its own.** Each Monday a GitHub Action adds last week's phone, chat and email data, runs 13 data quality checks, scores last week's forecast against what actually came in, staffs next week with Erlang C, writes a plain-English [Monday recap](docs/weekly_recap.md), and republishes the dashboard and the CSVs behind the Power BI report. Every run is logged in [`data/run_log.csv`](data/run_log.csv). The finding above and the key numbers below are the case study as of Nov 30, 2026 and stay fixed; the "Last week" section at the top of the dashboard moves every Monday.

![dashboard](docs/screenshot.png)

## What it does

| Step | File | What happens |
|---|---|---|
| 1 | `generate_data.py` | Builds two years (Dec 2024 to Nov 2026) of simulated exports for three fictional brands (Larchwood apparel, Tidepool sandals, Scree packs): half-hour ACD stats for phone and chat, the staffing roster, the email queue, contact reasons with CSAT surveys, weekly agent adherence, units sold and warranty claims. Fixed seed, so every number reproduces. |
| 2 | `erlang.py` | Erlang C, the standard contact center staffing formula, with a self-check against the textbook factorial version. |
| 3 | `analysis.sql` | 12 named SQLite queries: monthly scorecard, daily roll-ups, the weekday x half-hour heatmap, brand KPIs, contact reasons with FCR and CSAT, CSAT by service level band, email response, warranty claim rates and sold-month cohorts, and adherence. |
| 4 | `analyze.py` | Runs the data checks first (stops on a failure), then the SQL on the case study data (through Nov 30, 2026); compares agents needed vs agents on queue for every half hour; tests a same-hours rebalance; forecasts daily contacts and scores the forecast on 9 held-out weeks; staffs Cyber week (Dec 1 to 7, 2026) half hour by half hour; sizes the business cases; runs self-checks; then `weekly.py` for the live weekly section; writes `docs/index.html`. |
| 5 | `build_excel.py` | Writes the Excel calculator with live formulas (`POISSON.DIST` Erlang C, `COUNTIF`, `SUMIFS`, `MAXIFS`, conditional formatting, a chart). Change the goal or adherence and all 336 half hours re-staff. |
| 6 | `check_excel.py` | Recalculates the workbook in LibreOffice and checks every half hour against `erlang.py`. |
| 7 | `powerbi/CustomerCare.pbip` | The same data as a 6-page Power BI report (see below). |

## The weekly workflow

| Step | File | What it does |
|---|---|---|
| 1. Get the new week | `update_data.py` | Appends every day up to last Sunday: half-hour phone and chat stats, the roster, email, contact reasons and surveys, and the weekly adherence report (here simulated; in a real job, the exports from the phone system and WFM tool). History is never rewritten. |
| 2. Check the data | `checks.py` | 13 checks: expected columns, no blanks or duplicates, all 24 half hours every day, no missing days, answered + abandoned = offered, handle times in range, agents on queue never above scheduled, **phone and chat contacts tie out between the ACD and the contact reason export**, surveys never above contacts, the email backlog rolls forward day to day, and every agent has an adherence row every week. One failure stops the run, so bad data never reaches the dashboard. |
| 3. Score the forecast | `weekly.py` | Each run logs next week's daily forecast in `data/forecast_log.csv`; a week later the actuals are filled in and the week is scored (WAPE and bias, against a same-weekday-last-week baseline). A logged forecast is never changed. The first run backfilled 13 weeks as a labeled backtest. |
| 4. Recap and staff next week | `weekly.py` | Last week vs the week before and the same week last year, the worst half hours, agents under the adherence goal, and next week's agent hours needed vs the roster (every half hour in `data/next_week_plan.csv`). Written to `docs/weekly_recap.md`. |
| 5. Publish and log | `run.py`, `.github/workflows/weekly-refresh.yml` | Runs steps 1 to 4 plus the case study, commits the new data and dashboard, adds a row to `data/run_log.csv`, and GitHub Pages republishes. |

**Runbook**

1. Nothing to do on a normal Monday: the Action runs at 6 AM Denver time. To run it early, open the **Actions** tab, pick **Weekly refresh**, and click **Run workflow**.
2. If a run fails, GitHub emails the repo owner. Open the run: a failed data check prints which rule broke (for example "Phone and chat contacts tie out..."). Nothing was published, so the dashboard still shows last week. Fix or re-pull the export, then run it again.
3. To run it on your own computer: `pip install -r requirements.txt`, then `python run.py`.
4. After a run, click **Refresh** in Power BI Desktop to pull the new CSVs.
5. `python test_pipeline.py` checks the pipeline itself: two weekly updates must equal one two-week update, running the same week twice adds nothing, and a file with a missing half hour or a missing day must fail the checks.

## Power BI report

`powerbi/CustomerCare.pbip` opens in Power BI Desktop. Click **Refresh**: it loads the CSVs from this GitHub repo (the `BaseUrl` parameter), so each refresh picks up the latest weekly run. Six pages:

| Page | What it shows |
|---|---|
| Weekly scorecard | Last full week: contacts, service level, change vs the week before, abandons, CSAT. Weekly service level with a rolling 4-week line and the 80% goal; contacts vs the same weeks last year; a brand scorecard. Channel slicer. |
| Intraday | Service level by half hour and weekday, contacts by half hour, and the flat roster on top of it. |
| Next week staffing | Erlang C agent hours needed vs the roster, by half hour and by day, plus schedule adherence by agent. |
| Forecast accuracy | Daily actual vs forecast, WAPE and bias for the last 8 weeks, and a table that scores every week. |
| Contact reasons and CSAT | Share of contacts, first contact resolution and CSAT by reason; CSAT and service level by month. |
| Warranty | Claims per 100 units by sold month (Merino Zip Hoodie vs everything else), claims by defect and by product. |

The model is a star schema: fact tables (Intervals, Staffing, Reasons, Email, Adherence, Forecast, NextWeek, UnitsSold, Claims) joined to a DAX `Calendar` table (marked as the date table), Brands, Channels, Products and Agents. Rates are measures that divide sums (never averages of percentages). Time intelligence: `Contacts Last Year` and `Service Level Last Year` use `DATEADD(-364 days)` so Mondays line up with Mondays; `Service Level Rolling 4 Weeks` uses `DATESINPERIOD`; `Contacts Month to Date`; and the "last week" cards find the last Sunday in the data with `WEEKDAY` and `DATESBETWEEN`, so they move on their own every Monday.

## Key numbers

The case study, data through Nov 30, 2026:

| | |
|---|---|
| Phone service level, last 12 months | 52.4% (prior year 66.4%, goal 80%) |
| Phone abandon rate | 21.6% |
| Same hours, rebalanced to the intraday curve | phone 54.8% → 67.0%, chat 70.8% → 80.3% (8 weeks before Black Friday) |
| Hiring to reach 80% | 1.8 phone + 0.4 chat FTE |
| Forecast error (WAPE, 9 held-out weeks) | 6.2% vs 11.2% for a same-weekday-last-week baseline |
| Cyber week | needs 3,421 scheduled agent hours vs 1,488 on the normal roster (2.3x) |
| CSAT by day's service level | 64.5% under 50% SL, 85.3% at 80%+ |
| Merino Zip Hoodie warranty claims | 1.32 → 4.09 per 100 units after April 2025, mostly zippers |

## The math, in plain words

- **Service level** = contacts answered within 30 seconds / contacts offered. Rates are always summed numerator over summed denominator, never an average of daily percentages.
- **Traffic** = contacts x average handle time / 1,800 seconds. 10 Erlangs means 10 agents would be busy every second of the half hour.
- **Erlang C** gives the chance a contact waits with N agents. Service level = 1 - P(wait) x e^(-(N - traffic) x 30 / AHT). Agents needed is the smallest N that reaches 80%. Agents to schedule = needed / 90% adherence.
- **Forecast** = the same weekday 364 days earlier x growth (last 8 weeks vs the same 8 weeks a year before). 364 days keeps weekdays and Black Friday aligned. One-off events (the Dec 2025 carrier delay, measured at +26%) come out of the base first so they don't repeat.
- **Warranty cohorts** group claims by the month the unit was sold, and only count months with 6+ months on the market, so recent products don't look falsely good.

## Recommendations (from the dashboard)

1. Rebuild the roster around the intraday curve: more agents 9:30 to 11:30 and 1:30 to 3:30, fewer after 5 pm.
2. Add about 2.2 FTE for growth and re-forecast monthly.
3. Staff Cyber week from the forecast: 2.3x the normal roster's hours.
4. Test proactive shipping updates. If they deflect 25% of order-status contacts (an assumption to A/B test), that's about 44,000 fewer contacts and 4,200 agent hours a year.
5. Send the hoodie zipper data to the Larchwood product team (about $19K of extra claim cost in the next 12 months at the current rate).
6. Coach the 4 agents under the adherence goal.

## Run it

```bash
pip install -r requirements.txt openpyxl
python run.py             # the weekly job: add last week, check, analyze, recap
python test_pipeline.py   # tests for the weekly pipeline
python erlang.py          # Erlang C self-check
python build_excel.py     # writes excel/staffing_calculator.xlsx (Cyber week case study)
python check_excel.py     # optional, needs LibreOffice
python generate_data.py   # only to start over: rebuilds data/ as of Nov 30, 2026 and clears the weekly logs
```

*The brands, agents and numbers are simulated. The methods (Erlang C, service level, adherence, WAPE, cohort claim rates) are the ones used on real contact center and warranty data.*

Built by Anthony Granados.
