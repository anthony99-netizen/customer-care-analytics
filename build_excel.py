"""Write excel/staffing_calculator.xlsx: an Erlang C staffing calculator with live formulas.

Everything is a formula an Excel user can follow, so changing the service level goal or the
adherence allowance on the Calculator sheet re-staffs the whole Cyber week plan.
Run after analyze.py (it reads data/next_week_staffing.csv).
"""
from pathlib import Path
import pandas as pd
from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter as L
from openpyxl.worksheet.table import Table, TableStyleInfo

ROOT = Path(__file__).parent
nxt = pd.read_csv(ROOT / "data" / "next_week_staffing.csv")
HELPERS = 15  # SL is tried for N0 .. N0+14 agents; the plan check below proves that's enough

HEAD = Font(bold=True, color="FFFFFF")
FILL = PatternFill("solid", fgColor="1F2A30")
INPUT = PatternFill("solid", fgColor="FFF2CC")
RED = PatternFill("solid", fgColor="F8C9B5")


def header(ws, row, names):
    for i, n in enumerate(names, 1):
        c = ws.cell(row, i, n)
        c.font, c.fill, c.alignment = HEAD, FILL, Alignment(wrap_text=True, vertical="center")


def sl(n, a, aht, t):
    """Erlang C service level as an Excel formula (POISSON.DIST gives the Erlang terms)."""
    pw = f"_xlfn.POISSON.DIST({n},{a},FALSE)/(_xlfn.POISSON.DIST({n},{a},FALSE)+(1-{a}/{n})*_xlfn.POISSON.DIST({n}-1,{a},TRUE))"
    return f"IF({n}<={a},0,1-{pw}*EXP(-({n}-{a})*{t}/{aht}))"


wb = Workbook()

# ---------------- Read me ----------------
ws = wb.active
ws.title = "Read me"
lines = [
    ("Customer care staffing calculator", True),
    ("Built by Anthony Granados. Data is simulated for fictional brands; the math is standard contact center Erlang C.", False),
    ("", False),
    ("Calculator: type a volume, handle time and goal (yellow cells) to get agents needed for one half hour.", False),
    ("Cyber week plan: every half hour of Dec 1-7, 2026 (forecast from analyze.py), staffed with the same formulas.", False),
    ("Daily summary: hours needed vs today's roster per day, with a chart.", False),
    ("", False),
    ("Change the goal or the adherence allowance on the Calculator sheet and the whole plan updates.", False),
    ("", False),
    ("How it works", True),
    ("Traffic (Erlangs) = contacts x AHT / interval seconds. It is how many agents would be busy every second.", False),
    ("P(wait) = Erlang C. Service level = 1 - P(wait) x EXP(-(agents - traffic) x goal seconds / AHT).", False),
    ("Agents needed = the smallest number whose service level reaches the goal.", False),
    ("Agents to schedule = agents needed / adherence (people are on breaks, in meetings, off queue).", False),
]
for i, (t, bold) in enumerate(lines, 1):
    ws.cell(i, 1, t).font = Font(bold=bold, size=14 if i == 1 else 11)
ws.column_dimensions["A"].width = 110

# ---------------- Calculator ----------------
c = wb.create_sheet("Calculator")
c["A1"] = "Erlang C calculator (one half hour)"
c["A1"].font = Font(bold=True, size=14)
inputs = [("Contacts in the interval", 120), ("Average handle time (seconds)", 400), ("Interval length (seconds)", 1800),
          ("Service level goal", 0.80), ("Answer within (seconds)", 30), ("Adherence allowance", 0.90)]
for i, (k, v) in enumerate(inputs, 3):
    c.cell(i, 1, k)
    c.cell(i, 2, v).fill = INPUT
c["B6"].number_format = c["B8"].number_format = "0%"
c["A10"], c["B10"] = "Traffic (Erlangs)", "=B3*B4/B5"
c["A11"], c["B11"] = "Agents needed on queue", f"=INT(B10)+1+COUNTIF(C15:C{14 + HELPERS * 2},\"<\"&B6)"
c["A12"], c["B12"] = "Agents to schedule", "=ROUNDUP(B11/B8,0)"
for r in (10, 11, 12):
    c.cell(r, 1).font = c.cell(r, 2).font = Font(bold=True)
c["B10"].number_format = "0.00"
header(c, 14, ["Agents", "P(wait)", "Service level", "Avg speed of answer (s)", "Occupancy"])
for i in range(HELPERS * 2):
    r = 15 + i
    c.cell(r, 1, f"=INT($B$10)+1+{i}")
    n, a = f"A{r}", "$B$10"
    c.cell(r, 2, f"=_xlfn.POISSON.DIST({n},{a},FALSE)/(_xlfn.POISSON.DIST({n},{a},FALSE)+(1-{a}/{n})*_xlfn.POISSON.DIST({n}-1,{a},TRUE))").number_format = "0.0%"
    c.cell(r, 3, "=" + sl(n, a, "$B$4", "$B$7")).number_format = "0.0%"
    c.cell(r, 4, f"=B{r}*$B$4/({n}-{a})").number_format = "0"
    c.cell(r, 5, f"={a}/{n}").number_format = "0%"
c.conditional_formatting.add(f"C15:C{14 + HELPERS * 2}", CellIsRule(operator="lessThan", formula=["$B$6"], fill=RED))
for col, w in zip("ABCDE", (34, 12, 14, 22, 12)):
    c.column_dimensions[col].width = w

# ---------------- Cyber week plan ----------------
p = wb.create_sheet("Cyber week plan")
cols = ["Date", "Day", "Interval", "Channel", "Forecast contacts", "AHT (s)", "Traffic", "First N"] + \
       [f"SL @ N+{k}" for k in range(HELPERS)] + ["Agents needed", "Agents to schedule", "Current roster", "Gap"]
header(p, 1, cols)
h0, h1 = 9, 8 + HELPERS  # helper columns
need, sched, roster, gap = (L(h1 + k) for k in (1, 2, 3, 4))
for i, r in enumerate(nxt.itertuples(), 2):
    p.cell(i, 1, pd.Timestamp(r.date).to_pydatetime()).number_format = "yyyy-mm-dd"
    p.cell(i, 2, r.day); p.cell(i, 3, r.interval); p.cell(i, 4, r.channel)
    p.cell(i, 5, r.forecast); p.cell(i, 6, r.aht_sec)
    p.cell(i, 7, f"=E{i}*F{i}/Calculator!$B$5").number_format = "0.00"
    p.cell(i, 8, f"=INT(G{i})+1")
    for k in range(HELPERS):
        p.cell(i, h0 + k, "=" + sl(f"(H{i}+{k})", f"G{i}", f"F{i}", "Calculator!$B$7")).number_format = "0%"
    p.cell(i, h1 + 1, f"=H{i}+COUNTIF({L(h0)}{i}:{L(h1)}{i},\"<\"&Calculator!$B$6)")
    p.cell(i, h1 + 2, f"=ROUNDUP({need}{i}/Calculator!$B$8,0)")
    p.cell(i, h1 + 3, r.current_roster)
    p.cell(i, h1 + 4, f"={roster}{i}-{sched}{i}")
last = len(nxt) + 1
p.conditional_formatting.add(f"{gap}2:{gap}{last}", CellIsRule(operator="lessThan", formula=["0"], fill=RED))
for k in range(h0, h1 + 1):
    p.column_dimensions[L(k)].outlineLevel = 1
    p.column_dimensions[L(k)].hidden = True
p.add_table(Table(displayName="CyberWeek", ref=f"A1:{gap}{last}", tableStyleInfo=TableStyleInfo(name="TableStyleLight9", showRowStripes=True)))
p.freeze_panes = "E2"
for col, w in zip("ABCDEFGH", (12, 6, 9, 9, 11, 8, 9, 8)):
    p.column_dimensions[col].width = w
for col in (need, sched, roster, gap):
    p.column_dimensions[col].width = 11

# ---------------- Daily summary ----------------
s = wb.create_sheet("Daily summary")
header(s, 1, ["Date", "Channel", "Forecast contacts", "Peak agents to schedule", "Hours needed", "Hours rostered", "Gap (hours)"])
pairs = nxt[["date", "channel"]].drop_duplicates().values
P = "'Cyber week plan'!"
for i, (d, ch) in enumerate(pairs, 2):
    s.cell(i, 1, pd.Timestamp(d).to_pydatetime()).number_format = "ddd mmm d"
    s.cell(i, 2, ch)
    crit = f"{P}$A$2:$A${last},A{i},{P}$D$2:$D${last},B{i}"
    s.cell(i, 3, f"=ROUND(SUMIFS({P}$E$2:$E${last},{crit}),0)")
    s.cell(i, 4, f"=_xlfn.MAXIFS({P}${sched}$2:${sched}${last},{crit})")
    s.cell(i, 5, f"=SUMIFS({P}${sched}$2:${sched}${last},{crit})/2")
    s.cell(i, 6, f"=SUMIFS({P}${roster}$2:${roster}${last},{crit})/2")
    s.cell(i, 7, f"=F{i}-E{i}")
n = len(pairs) + 1
s.cell(n + 1, 1, "Total").font = Font(bold=True)
for col in "CEFG":
    s[f"{col}{n + 1}"] = f"=SUM({col}2:{col}{n})"
    s[f"{col}{n + 1}"].font = Font(bold=True)
s.conditional_formatting.add(f"G2:G{n + 1}", CellIsRule(operator="lessThan", formula=["0"], fill=RED))
for col, w in zip("ABCDEFG", (14, 10, 12, 14, 12, 13, 11)):
    s.column_dimensions[col].width = w
ch = BarChart()
ch.title, ch.y_axis.title = "Hours needed vs rostered", "Agent hours"
ch.add_data(Reference(s, min_col=5, max_col=6, min_row=1, max_row=n), titles_from_data=True)
ch.set_categories(Reference(s, min_col=1, min_row=2, max_row=n))
ch.height, ch.width = 9, 22
s.add_chart(ch, "I2")

out = ROOT / "excel"
out.mkdir(exist_ok=True)
wb.save(out / "staffing_calculator.xlsx")
print("wrote", out / "staffing_calculator.xlsx")
