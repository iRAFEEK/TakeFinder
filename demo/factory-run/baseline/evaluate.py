"""Run with python3 evaluate.py [cases.json] [windows.json]."""
import json
import sys
from pathlib import Path

from search import search

root = Path(__file__).resolve().parent
cases = json.loads(Path(sys.argv[1] if len(sys.argv) > 1 else root / "cases.json").read_text())
windows = json.loads(Path(sys.argv[2] if len(sys.argv) > 2 else root / "windows.json").read_text())
failed = 0
for case in cases:
    hits = search(case["query"], windows)
    hit = hits[0] if hits else None
    ok = hit and hit["clip"] == case["clip"] and abs(hit["start"] - case["second"]) <= 2
    print("PASS" if ok else "FAIL", case["query"], "=>", (hit["clip"], hit["start"]) if hit else "no match")
    failed += int(not ok)
sys.exit(int(failed > 0))
