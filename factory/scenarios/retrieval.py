"""Black-box checks for combining visual, spoken-language, and lexical evidence."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path.cwd()))
from retrieval import rank_signals

def check(label, rows, expected):
    before = list(rows)
    got = rank_signals(rows)
    assert got == expected and rows == before, (label,got,expected)
    print("PASS",label)
check("empty",[],[])
check("description without shared words",[(0,.03,.01), (0,.76,.10)], [1,0])
check("visible action in silent footage",[(0,.1,.09), (0,.02,.39)], [1,0])
check("exact plus semantic support",[(.1,.12,.1), (1,.8,.34)], [1,0])
check("stable ordering",[(.6,.3,.17)]*3, [0,1,2])
check("agreement between clues",[(.5,.45,.11),(.5,.45,.30)], [1,0])
