# Customer Care Analytics

**Finding:** phone service level at a three-brand outdoor care team fell from **66% to 52%** answered in 30 seconds (goal: 80%) while contacts grew **17%**. The cause is the roster: the same number of agents on every half hour, sized on last year's volume. **Rebalancing the hours the team already has lifts phone to about 67% and chat to 80%**; the rest of the gap is **2.2 FTE**. Along the way: "where is my order?" is 32% of contacts, satisfaction drops 21 points on bad-queue days, and one product's warranty claims tripled after a zipper change.

**[Live dashboard](https://anthony99-netizen.github.io/customer-care-analytics/)** · **[Excel staffing calculator](excel/staffing_calculator.xlsx)** · Python (pandas) · SQL (SQLite) · Excel · HTML/SVG

![dashboard](docs/screenshot.png)

## What it does

| Step | File | What happens |
|---|---|---|
| 1 | `generate_data.py` | Builds two years (Dec 2024 to Nov 2026) of simulated exports for three fictional brands (Larchwood apparel, Tidepool sandals, Scree packs): half-hour ACD stats for phone and chat, the staffing roster, the email queue, contact reasons with CSAT surveys, weekly agent adherence, units sold and warranty claims. Fixed seed, so every number reproduces. |
| 2 | `erlang.py` | Erlang C, the standard contact center staffing formula, with a self-check against the textbook factorial version. |
| 3 | `analysis.sql` | 12 named SQLite queries: monthly scorecard, daily roll-ups, the weekday x half-hour heatmap, brand KPIs, contact reasons with FCR and CSAT, CSAT by service level band, email response, warranty claim rates and sold-month cohorts, and adherence. |
| 4 | `analyze.py` | Runs the SQL; compares agents needed vs agents on queue for every half hour; tests a same-hours rebalance; forecasts daily contacts and scores the forecast on 9 held-out weeks; staffs Cyber week (Dec 1 to 7, 2026) half hour by half hour; sizes the business cases; runs self-checks; writes `docs/index.html`. |
| 5 | `build_excel.py` | Writes the Excel calculator with live formulas (`POISSON.DIST` Erlang C, `COUNTIF`, `SUMIFS`, `MAXIFS`, conditional formatting, a chart). Change the goal or adherence and all 336 half hours re-staff. |
| 6 | `check_excel.py` | Recalculates the workbook in LibreOffice and checks every half hour against `erlang.py`. |

## Key numbers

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
pip install pandas openpyxl
python generate_data.py   # writes data/*.csv
python erlang.py          # self-check
python analyze.py         # prints findings, writes docs/index.html and data/next_week_staffing.csv
python build_excel.py     # writes excel/staffing_calculator.xlsx
python check_excel.py     # optional, needs LibreOffice
```

*The brands, agents and numbers are simulated. The methods (Erlang C, service level, adherence, WAPE, cohort claim rates) are the ones used on real contact center and warranty data.*

Built by Anthony Granados.
