import sys
from pathlib import Path

SERVICE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE))                               # import train.py / scope_model.py
sys.path.insert(0, str(SERVICE.parents[1] / "rag-service"))    # the rule guard, as the baseline
