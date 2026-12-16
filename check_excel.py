"""Recalculate the workbook in LibreOffice and check its formulas against erlang.py.
Needs LibreOffice (soffice) on PATH. Run after build_excel.py."""
import subprocess, tempfile
from pathlib import Path
import pandas as pd
from openpyxl import load_workbook
from erlang import agents_needed

ROOT = Path(__file__).parent
with tempfile.TemporaryDirectory() as tmp:
    subprocess.run(["soffice", "--headless", "--convert-to", "xlsx", "--outdir", tmp,
                    str(ROOT / "excel" / "staffing_calculator.xlsx")], check=True, capture_output=True)
    wb = load_workbook(Path(tmp) / "staffing_calculator.xlsx", data_only=True)
calc = wb["Calculator"]
assert calc["B11"].value == agents_needed(120, 400, 1800, .8, 30), calc["B11"].value
plan = wb["Cyber week plan"]
hdr = [c.value for c in plan[1]]
got = [r[hdr.index("Agents needed")] for r in plan.iter_rows(min_row=2, values_only=True)]
first = [r[hdr.index("First N")] for r in plan.iter_rows(min_row=2, values_only=True)]
want = pd.read_csv(ROOT / "data" / "next_week_staffing.csv").required_on_queue.tolist()
assert got == want, [(i, g, w) for i, (g, w) in enumerate(zip(got, want)) if g != w][:5]
assert max(g - f for g, f in zip(got, first)) < 15, "helper columns too few"
tot = wb["Daily summary"]
print("excel ok:", len(got), "half hours match erlang.py; calculator says", calc["B11"].value, "agents for 120 calls")
