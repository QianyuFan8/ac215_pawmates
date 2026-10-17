import sys
from pathlib import Path

SERVICE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE))                       # import app.* like the container does
sys.path.insert(0, str(SERVICE.parents[1] / "tools"))  # tools/evaluate_case.py
