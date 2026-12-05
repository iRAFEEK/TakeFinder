"""Build a new JSON-in/JSON-out Python tool from one product idea."""
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

from model_worker import complete

FACTORY = Path(__file__).resolve().parent


def build(idea):
    run = FACTORY.parent / ".factory-runs" / ("product-" + uuid.uuid4().hex[:10])
    project = run / "project"
    project.mkdir(parents=True)
    print(f"Product run: {run}", flush=True)
    spec = complete(
        f"Design a small runnable offline Python CLI for this idea: {idea}. "
        "Its interface accepts one JSON input via stdin and returns one JSON output. "
        "Define a deterministic usable core with unambiguous fields, types, edge cases and outputs. "
        'Return {"contract":"..."} in under 180 words.', project, [])["contract"]
    (run / "contract.txt").write_text(spec)
    qa = complete(
        "You own independent acceptance testing. Given this contract, return exactly "
        '{"cases":[{"input":{}, "expected":{}}]} with three distinct concrete examples, '
        "including a boundary case. Derive exact JSON outputs from the contract.\n" + spec,
        project, [])
    review = complete(
        "Audit each proposed QA answer against the original goal and contract, including boundary arithmetic. "
        "Correct any expected answer that contradicts the goal. Return JSON with a cases array of input/expected pairs.\n"
        + json.dumps(dict(goal=idea, contract=spec, proposed=qa)), project, [])
    cases = review["cases"]
    if not isinstance(cases, list) or not 3 <= len(cases) <= 10:
        raise ValueError("QA must supply between three and ten scenarios.")
    if any(set(case) != {"input", "expected"} for case in cases):
        raise ValueError("Invalid acceptance scenario.")
    if len({json.dumps(c["input"], sort_keys=True) for c in cases}) != len(cases):
        raise ValueError("Repeated QA input.")
    (run / "cases.json").write_text(json.dumps(cases, indent=2))
    # Only fixed harness code executes. The model's QA output is inert JSON.
    verifier = run / "acceptance.py"
    verifier.write_text((FACTORY / "scenarios/tool.py").read_text().replace(
        "CASES = []", "CASES = " + repr(cases)))
    subprocess.run(["git","init","-q"],cwd=project,check=True)
    subprocess.run(["git","-c","user.name=TakeFinder Factory","-c","user.email=factory@localhost",
                    "commit","--allow-empty","-qm","Empty product baseline"],cwd=project,check=True)
    args = [sys.executable, str(FACTORY / "run.py"), f"{idea}\nContract: {spec}\nImplement main.py using the Python standard library.",
            "--agent","model","--edit","main.py","--check",str(verifier)]
    subprocess.run(args,cwd=project,check=True)
    patch, = (project / ".factory-runs").glob("*/verified.patch")
    subprocess.run(["git","apply",str(patch)],cwd=project,check=True)
    print(f"Verified product: {project / 'main.py'}", flush=True)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit('Usage: python3 factory/prototype.py "product idea"')
    build(sys.argv[1])
