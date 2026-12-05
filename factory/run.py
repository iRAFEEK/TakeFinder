"""Generate a product candidate with a noninteractive coding agent and external gates."""
import argparse
import datetime
import json
from pathlib import Path
import os
import shutil
import subprocess
import sys
import time
import uuid
from model_worker import work


def command(args, cwd, **kwargs):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                          timeout=kwargs.pop("timeout", 300), **kwargs)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("idea", help="Product requirement in plain language")
    cli.add_argument("--agent", choices=["model", "codex", "attached", "rank-learner", "team"], default="codex")
    cli.add_argument("--check", default=str(Path(__file__).resolve().parent / "scenarios/moments.py"), help="Path to independent Python acceptance script. Runs with candidate as cwd.")
    cli.add_argument("--edit", action="append", help="Product file available to the model; repeat for multiple files.")
    args = cli.parse_args()
    root = Path(command(["git", "rev-parse", "--show-toplevel"], ".",
                        check=True).stdout.strip())
    check = Path(args.check).resolve(strict=True)
    run = root / ".factory-runs" / uuid.uuid4().hex[:12]
    run.mkdir(parents=True)
    print("Run directory:", run, flush=True)
    candidate = run / "candidate"
    command(["git", "clone", "--quiet", "--no-hardlinks", str(root), str(candidate)], root, check=True)
    verifier = run / "acceptance.py"
    shutil.copyfile(check, verifier)
    report = dict(idea=args.idea, agent=args.agent,
                  base=command(["git", "rev-parse", "HEAD"], candidate, check=True).stdout.strip(),
                  stages=[])
    def record(stage, **data):
        report["stages"].append(dict(stage=stage, utc=datetime.datetime.now(datetime.timezone.utc).isoformat(), **data))
        tmp = run / "report.tmp"
        tmp.write_text(json.dumps(report, indent=2))
        tmp.replace(run / "report.json")
        print(f"{stage} {data.get('role', '')}".strip(), flush=True)

    from team import Team
    team = Team(candidate, args.edit or ["search.py"], args.idea, record) if args.agent == "team" else None

    def ask(stage, instruction):
        prompt = f"Product idea: {args.idea}\n{instruction}"
        (run / (stage + ".prompt")).write_text(prompt)
        if team:
            return team.plan() if stage == "plan" else team.act("software_engineer", instruction)
        if args.agent == "rank-learner":
            from rank_learner import build
            if stage == "plan":
                return "Fit weights from labeled relevance preferences, compile the scoring function, and independently verify its behavior on held-out comparisons."
            return build(candidate)
        if args.agent == "model":
            return work(stage, prompt, candidate, args.edit or ["search.py"])
        if args.agent == "attached":
            # Protocol for a coding agent already running in an IDE.
            response = run / (stage + ".response")
            print("Awaiting attached agent:", response, flush=True)
            deadline = time.monotonic() + 600
            while not response.is_file():
                if time.monotonic() >= deadline:
                    raise TimeoutError(stage)
                time.sleep(0.5)
            return response.read_text()
        result = command(["codex", "exec", "--ephemeral", "-s",
                          "read-only" if stage == "plan" else "workspace-write",
                          "-o", str(candidate / ".agent-response"), "-"], candidate,
                         input=prompt, timeout=600)
        if result.returncode:
            raise RuntimeError(result.stderr[-1600:])
        path = candidate / ".agent-response"
        response = path.read_text()
        path.unlink()
        return response

    def verify(checkout=None):
        env = {k:v for k,v in os.environ.items() if k in {"PATH","LANG","TMPDIR","TAKEFINDER_MODELS","SYSTEMROOT","NODE_PATH","PLAYWRIGHT_BROWSERS_PATH","BROWSER_BINARY"}}
        p = command([sys.executable, str(verifier)], checkout or candidate, timeout=180, env=env)
        return dict(passed=p.returncode == 0, output=(p.stdout + p.stderr)[-4000:])

    try:
        baseline = verify()
        record("baseline", **baseline)
        plan = ask("plan", "Produce concise observable acceptance criteria and a build plan. Do not edit code.")
        record("plan", text=plan)
        feedback = baseline["output"]
        for n in range(1, 4):
            response = ask(f"build-{n}", f"Implement in the candidate checkout. Preserve prior behavior. Do not change tests, factory, or Git history.\nPlan: {plan}\nObserved feedback: {feedback}")
            record("build", attempt=n, summary=response)
            command(["git", "add", "-N", "."], candidate, check=True)
            diff = command(["git", "diff", "--binary", report["base"]], candidate, check=True).stdout
            paths = command(["git","diff","--name-only",report["base"]], candidate,check=True).stdout.splitlines()
            if any(p.startswith(("factory/", ".github/")) or p in {"evaluate.py","cases.json","windows.json"} for p in paths):
                raise ValueError("Candidate changed protected evaluation or workflow files.")
            (run / f"attempt-{n}.patch").write_text(diff)
            if team:
                record("test_started", role="qa_engineer")
            outcome = verify()
            record("verification", attempt=n, **outcome)
            qa_feedback = team.act("qa_engineer", json.dumps(outcome)) if team else ""
            if outcome["passed"] and diff:
                replay = run / f"replay-{n}"
                command(["git", "clone", "--quiet", "--no-hardlinks", str(root), str(replay)], root, check=True)
                command(["git", "checkout", "--quiet", "--detach", report["base"]], replay, check=True)
                command(["git", "apply", "-"], replay, input=diff, check=True)
                replay_result = verify(replay)
                record("clean_replay", attempt=n, **replay_result)
                if not replay_result["passed"]:
                    feedback = replay_result["output"]
                    continue
                if team:
                    team.act("release_engineer", json.dumps(replay_result) + "\n" + qa_feedback)
                (run / "verified.patch").write_text(diff)
                record("verified", changed=paths)
                return 0
            feedback = (outcome["output"] + "\n" + qa_feedback) if diff else "No product change was produced."
        record("failed", reason="Attempt limit reached")
    except Exception as exc:
        record("failed", reason=str(exc))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
