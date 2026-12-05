"""Run independent structured examples against a candidate CLI."""
import json
import subprocess
import sys

CASES = []
if not CASES:
    sys.exit("No scenarios configured.")
for i, case in enumerate(CASES, 1):
    result = subprocess.run([sys.executable, "-I", "main.py"], input=json.dumps(case["input"]),
                            capture_output=True, text=True, timeout=5)
    if result.returncode:
        sys.exit(result.stderr[-500:])
    if json.loads(result.stdout) != case["expected"]:
        sys.exit(f"Failed scenario {i}: input {case['input']!r} produced {result.stdout[:180]!r}; expected {case['expected']!r}.")
    print(f"PASS scenario {i}")
