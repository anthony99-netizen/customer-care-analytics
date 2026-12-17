"""The weekly job in one command: add the newest week of data, check it, analyze it, rebuild the dashboard.

Run:  python run.py   (GitHub Actions runs this every Monday; see .github/workflows/weekly-refresh.yml)
"""
import subprocess, sys
from pathlib import Path

for script in ["update_data.py", "analyze.py"]:  # analyze.py runs the data checks first and stops if one fails
    print(f"\n== {script} ==", flush=True)
    subprocess.run([sys.executable, script], check=True, cwd=Path(__file__).parent)  # stops on the first failure
