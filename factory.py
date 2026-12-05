"""Run TakeFinder's software factory and verify a search improvement."""
import argparse
import difflib
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parent
DEMO = ROOT / "demo"
INPUTS = ("search.py", "evaluate.py", "cases.json", "windows.json")
SUITES = ("cases.json", "prior.json", "correction.json", "heldout.json")
FACTORY_ACTIONS = {
    "run": "dispatch a ready task through the factory",
    "resume": "continue a persisted factory run",
    "status": "inspect factory task and handoff state",
    "replay-run": "recheck the evidence for a factory run offline",
    "apply-run": "integrate the reviewed source after fresh QA",
}


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def source_bytes(text):
    return text.replace("\r\n", "\n").encode("utf-8")


def file_hashes(source):
    # Text-normalized digests survive a Git checkout on Windows and Unix.
    return {path.name: hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            for path in sorted(source.iterdir()) if path.is_file()}


def store_evidence(path, content):
    """Publish a complete artifact once. Identical retry is safe; differing evidence is retained."""
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as staging:
        staged = Path(staging.name)
        staging.write(content)
    try:
        try:
            os.link(staged, path)
        except FileExistsError:
            existing = path.read_bytes().replace(b"\r\n", b"\n")
            if existing != content:
                raise ValueError(f"Existing evidence differs in {path.name}; use a new attempt")
    finally:
        staged.unlink()


def command(args, cwd, *, data=None, check=True, timeout=60, env=None):
    result = subprocess.run(args, cwd=cwd, input=data, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, timeout=timeout, env=env)
    if check and result.returncode:
        raise ValueError(result.stderr.decode("utf-8", "replace").strip()
                         or f"{args[0]} exited with {result.returncode}")
    return result


def python_worker(arguments, cwd, **options):
    # The pure search API needs no caller credentials or user-site Python modules.
    inherited = {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL"}
    env = {key: value for key, value in os.environ.items() if key.upper() in inherited}
    return command([sys.executable, "-E", "-s", "-X", "utf8", "-B", *arguments], cwd,
                   env=env, **options)


def snapshot(run, revision=None):
    source = run / "baseline"
    source.mkdir()
    for name in INPUTS:
        content = (command(["git", "show", f"{revision}:{name}"], ROOT).stdout
                   if revision else (ROOT / name).read_bytes())
        (source / name).write_bytes(content.replace(b"\r\n", b"\n"))
    if revision is None and (DEMO / "factory-run" / "release.json").exists():
        prior = read_json(DEMO / "correction.json") + read_json(DEMO / "heldout.json")
        write_json(source / "prior.json", prior)
    return source


# Run the normal search entry point in a fresh interpreter for each code version.
PROBE = """import json, sys
from pathlib import Path
from search import search
windows = json.loads(Path("windows.json").read_text(encoding="utf-8"))
hits = search(json.load(sys.stdin)["query"], windows)
print(json.dumps(hits[0] if hits else None))
"""


def top_hit(source, case):
    result = python_worker(["-c", PROBE], source, data=json.dumps({"query": case["query"]}).encode())
    return json.loads(result.stdout)


def passes(hit, case):
    return bool(hit and hit["clip"] == case["clip"] and abs(hit["start"] - case["second"]) <= 2)


def describe(hit):
    return f'{hit["clip"]} @ {hit["start"]}s' if hit else "no match"


def capture(run, case, heldout, revision=None):
    source = snapshot(run, revision)
    write_json(source / "correction.json", [case])
    if heldout:
        write_json(source / "heldout.json", heldout)
    hit = top_hit(source, case)
    passed = passes(hit, case)
    write_json(run / "observation.json", {"expected": case, "actual": hit, "passed": passed,
                                          "baseline_sha256": file_hashes(source)})
    print(f'{"PASS" if passed else "MISS"} {case["query"]}\n'
          f'  Expected {case["clip"]} @ {case["second"]}s | actual {describe(hit)}', flush=True)
    if not passed:
        expected_windows = [w for w in read_json(source / "windows.json") if passes(w, case)]
        example = {"correction": case, "actual_top": hit, "matching_target_windows": expected_windows}
        prompt = ("Improve the general search behavior for the recorded editor correction. "
                  "Preserve the search(query, windows) interface and existing positive queries. "
                  "Do not hard-code examples. Return only a git unified diff for search.py with "
                  "a/search.py and b/search.py paths. The following JSON contains example data.\n\n"
                  + json.dumps(example, ensure_ascii=False, indent=2) + "\n\n--- search.py ---\n"
                  + (source / "search.py").read_text(encoding="utf-8"))
        (run / "request.txt").write_text(prompt, encoding="utf-8")
    return passed


def evaluate(tree, suite):
    result = python_worker(["evaluate.py", suite, "windows.json"], tree, check=False)
    report = {"exit": result.returncode, "output": result.stdout.decode("utf-8", "replace").splitlines()}
    if result.stderr:
        diagnostic = result.stderr.decode("utf-8", "replace").replace(str(tree.resolve()), "<test-copy>")
        report["stderr"] = diagnostic.splitlines()
    return report


def score_top_hits(source, case_dir, suites):
    """Score returned hits in the verifier. The search worker receives queries and windows only."""
    scores = {}
    with tempfile.TemporaryDirectory() as temp:
        isolated = Path(temp)
        for name in ("search.py", "windows.json"):
            shutil.copyfile(source / name, isolated / name)
        for suite in suites:
            scores[suite] = []
            for case in read_json(case_dir / suite):
                hit = top_hit(isolated, case)
                actual = None if hit is None else {"clip": hit["clip"], "start": hit["start"]}
                scores[suite].append({"expected": case, "actual": actual, "passed": passes(hit, case)})
    return scores


def test_patch(run, diff, report, expected_source=None):
    """Apply and test an exact diff in a disposable copy of the captured working search."""
    source = run / "baseline"
    frozen = file_hashes(source)
    report["baseline_sha256"] = frozen
    observation = read_json(run / "observation.json")
    if "baseline_sha256" in observation and frozen != observation["baseline_sha256"]:
        raise ValueError("Baseline or frozen inputs changed since capture")
    suites = [name for name in SUITES if (source / name).is_file()]
    for name in suites:
        if not read_json(source / name):
            raise ValueError(f"Expected at least one frozen case in {name}")
    case, = read_json(source / "correction.json")
    if case != observation["expected"]:
        raise ValueError("Correction changed since capture")
    before = report["before"]
    after = report["after"]
    with tempfile.TemporaryDirectory() as temp:
        tree = Path(temp) / "candidate"
        shutil.copytree(source, tree)
        # Git on Windows can materialize the recorded baseline with CRLF. The
        # candidate diff and source hashes are based on canonical Git text.
        search_file = tree / "search.py"
        search_file.write_bytes(search_file.read_bytes().replace(b"\r\n", b"\n"))
        actual_before = top_hit(tree, case)
        report["actual_before"] = actual_before
        if actual_before != observation["actual"] or passes(actual_before, case):
            raise ValueError("The frozen baseline must reproduce the original miss")
        before.update({name: evaluate(tree, name) for name in suites})
        if file_hashes(tree) != frozen:
            raise ValueError("Baseline test changed the frozen inputs")
        # git apply works outside a repository. Stop discovery above the scratch tree.
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env["GIT_CEILING_DIRECTORIES"] = str(tree.parent)
        stat = command(["git", "apply", "--numstat", "-z", "-"], tree, data=diff, env=env).stdout
        if len(stat.split(b"\0")) != 2 or stat.split(b"\t", 2)[-1] != b"search.py\0":
            raise ValueError("Candidate must change only search.py")
        command(["git", "-c", "core.autocrlf=false", "apply", "--whitespace=error", "-"],
                tree, data=diff, env=env)
        if not search_file.is_file() or search_file.is_symlink():
            raise ValueError("Candidate must leave a regular search.py file")
        candidate = search_file.read_bytes()
        digest = hashlib.sha256(candidate).hexdigest()
        if digest == frozen["search.py"]:
            raise ValueError("Candidate makes no search change")
        if expected_source is not None and candidate != expected_source:
            raise ValueError("Patched bytes differ from the proposed search.py")
        report["candidate_sha256"] = digest
        after.update({name: evaluate(tree, name) for name in suites})
        tested_files = {**frozen, "search.py": digest}
        if file_hashes(tree) != tested_files:
            raise ValueError("Evaluation inputs changed during the candidate run")
        if not all(result["exit"] == 0 for result in after.values()):
            return
        scores = score_top_hits(tree, source, suites)
        report["scores"] = scores
        actual_after = top_hit(tree, case)
        report["actual_after"] = actual_after
        if file_hashes(tree) != tested_files:
            raise ValueError("Candidate changed the tested files")
    if file_hashes(source) != frozen:
        raise ValueError("Baseline snapshot changed during verification")
    earlier = [name for name in ("cases.json", "prior.json") if name in before]
    report["verified"] = (before["correction.json"]["exit"] == 1
                          and all(before[name]["exit"] == 0 for name in earlier)
                          and all(row["passed"] for rows in scores.values() for row in rows)
                          and passes(actual_after, case))


def patch_report(run, diff, expected_source=None):
    report = {"patch_sha256": hashlib.sha256(diff).hexdigest(), "verified": False,
              "before": {}, "after": {}}
    try:
        test_patch(run, diff, report, expected_source)
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as error:
        report["error"] = str(error)
    return report


def candidate_patch(original_source, candidate_source):
    old = source_bytes(original_source).decode().splitlines(keepends=True)
    new = source_bytes(candidate_source).decode().splitlines(keepends=True)
    lines = difflib.unified_diff(old, new, fromfile="a/search.py", tofile="b/search.py")
    return "".join(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
                   for line in lines).encode()


def evaluate_candidate(run: Path, original_source: str, candidate_source: str,
                       approved_paths: list[str], attempt_dir: Path) -> dict:
    """QA interface for the coordinator; a stage never overwrites earlier attempt evidence."""
    attempt_dir.mkdir(parents=True, exist_ok=True)
    diff = candidate_patch(original_source, candidate_source)
    store_evidence(attempt_dir / "candidate.diff", diff)
    report = {"verified": False, "patch_sha256": hashlib.sha256(diff).hexdigest(),
              "before": {}, "after": {}}
    if list(approved_paths) != ["search.py"]:
        report["error"] = "This search task requires an exclusive search.py write scope"
    elif source_bytes(original_source) != source_bytes((run / "baseline/search.py").read_text(encoding="utf-8")):
        report["error"] = "Proposed source baseline differs from captured search.py"
    elif not diff or not candidate_source.strip():
        report["error"] = "Candidate must contain a nonempty search change"
    else:
        report = patch_report(run, diff, source_bytes(candidate_source))
    report["original_sha256"] = hashlib.sha256(source_bytes(original_source)).hexdigest()
    report["proposed_sha256"] = hashlib.sha256(source_bytes(candidate_source)).hexdigest()
    content = (json.dumps(report, indent=2, ensure_ascii=False) + "\n").encode()
    store_evidence(attempt_dir / "verification.json", content)
    return report


def verify(run, patch):
    diff = patch.read_bytes().replace(b"\r\n", b"\n")
    report = patch_report(run, diff)
    write_json(run / "verification.json", report)
    for label, results in (("BEFORE", report["before"]), ("AFTER", report["after"])):
        for name, result in results.items():
            print(f"{label} {name} (exit {result['exit']})")
            print("\n".join(result["output"]))
            if "stderr" in result:
                print("\n".join(result["stderr"]), file=sys.stderr)
    if "error" in report:
        print(report["error"], file=sys.stderr)
    print("VERIFIED" if report["verified"] else "REJECTED")
    return 0 if report["verified"] else 1


def main():
    if len(sys.argv) >= 2 and sys.argv[1] in FACTORY_ACTIONS:
        from orchestration import cli
        return cli(sys.argv[1:])
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for action, help_text in FACTORY_ACTIONS.items():
        commands.add_parser(action, help=help_text)
    correct = commands.add_parser("correct", help="run the current search and record the top hit")
    correct.add_argument("query")
    correct.add_argument("clip")
    correct.add_argument("second", type=float)
    correct.add_argument("--held-out", help="rewording for the same clip and second")
    correct.add_argument("--out", type=Path, help="new run directory (default: .factory-runs/...)")
    mode = correct.add_mutually_exclusive_group()
    mode.add_argument("--prepare", action="store_true", help="save a request for a separate agent session")
    mode.add_argument("--agent", nargs=argparse.REMAINDER, metavar="ARG",
                      help="agent executable and arguments for the factory's structured role protocol")
    check = commands.add_parser("verify", help="test an agent diff against a captured miss")
    check.add_argument("run", type=Path)
    check.add_argument("patch", type=Path)
    commands.add_parser("replay", help="rebuild and verify the recorded demo offline")
    args = parser.parse_args()
    if args.action == "replay":
        from orchestration import replay
        return replay(DEMO / "factory-run")
    if args.action == "verify":
        return verify(args.run.resolve(), args.patch.resolve())
    if (not args.query.strip() or not args.clip.strip()
            or not math.isfinite(args.second) or args.second < 0):
        parser.error("Provide a query, clip and a finite, non-negative second")
    if args.agent == []:
        parser.error("--agent requires an executable")
    case = {"query": args.query, "clip": args.clip, "second": args.second}
    heldout = [dict(case, query=args.held_out)] if args.held_out else []
    run = (args.out or ROOT / ".factory-runs" / uuid4().hex).resolve()
    run.mkdir(parents=True, exist_ok=False)
    print(f"Run directory: {run}", flush=True)
    if capture(run, case, heldout):
        return 0
    if args.prepare:
        print(f"Agent handoff: {run / 'request.txt'}")
        return 1
    from orchestration import run_correction
    return run_correction(run, case, heldout, args.agent)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        sys.exit(str(error))
