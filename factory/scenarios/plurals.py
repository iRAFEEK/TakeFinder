"""Regression gate for morphological matching and false positives."""
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path.cwd()))
from search import search

def hits(query, label):
    return bool(search(query, [dict(visual=label, speech="")]))

checks = [("notebooks","notebook",True),("badge","badges",True),
          ("boxes","box",True),("battery","batteries",True),
          ("glass","grass",False),("red","credit",False)]
for query,label,expected in checks:
    actual = hits(query,label)
    print(f"{query!r} against {label!r}: {actual}, expected {expected}",flush=True)
    if actual != expected:
        sys.exit(1)
subprocess.run([sys.executable,"evaluate.py"],check=True)
