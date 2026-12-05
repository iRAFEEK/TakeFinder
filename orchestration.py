"""Versioned work orders, independent agent sessions, review, QA and release handoffs."""
import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import factory as search_task
import production_agents

ROOT = Path(__file__).resolve().parent
BRAIN = ROOT / "brain"
RUNS = ROOT / ".factory-runs"
ROLES = ("planner", "engineer", "reviewer")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, value):
    temporary = path.with_name(path.name + "." + uuid4().hex + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def digest(value):
    data = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def shared():
    files = ["CONTEXT.md", "AGENTS.md", "brain/decisions.md"]
    files += [f"brain/{folder}/{role}.md" for role in ROLES for folder in ("roles", "guardians")]
    docs = {p: (ROOT / p).read_text(encoding="utf-8") for p in files}
    version = re.search(r"^Context version: (\S+)$", docs["CONTEXT.md"], re.M)
    if not version:
        raise ValueError("Missing context version in CONTEXT.md")
    return {"version": version[1], "hash": digest(docs), "documents": docs}


def backlog():
    data = read(BRAIN / "backlog.json")
    if data["context_version"] != shared()["version"]:
        raise ValueError("Backlog and shared context versions differ")
    tasks = {task["id"]: task for task in data["tasks"]}
    if len(tasks) != len(data["tasks"]):
        raise ValueError("Duplicate task ID in backlog")
    for task in tasks.values():
        validate_task(task)
        if set(task["depends_on"]) - tasks.keys():
            raise ValueError("Unknown dependency for " + task["id"])
    return tasks


def validate_task(task):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", task["id"]):
        raise ValueError("Invalid task ID")
    if task["kind"] not in ("search-correction", "file-change"):
        raise ValueError("Unsupported task kind")
    if not 1 <= task["max_attempts"] <= 10 or len(task["allowed_paths"]) != 1:
        raise ValueError("Task needs one authorized file and a bounded attempt limit")
    path = Path(task["allowed_paths"][0])
    if path.is_absolute() or ".." in path.parts or ".git" in path.parts or not path.name:
        raise ValueError("Invalid authorized file path")
    if task["kind"] == "search-correction" and task["allowed_paths"] != ["search.py"]:
        raise ValueError("Search tasks own search.py")


def now():
    return datetime.now(timezone.utc).isoformat()


def log(run, state, kind, sender, receiver, summary, artifacts=()):
    event = {"id": len(state["messages"]) + 1, "time": now(), "task": state["task"]["id"],
             "context_version": state["context_version"], "context_hash": state["context_hash"],
             "type": kind, "from": sender, "to": receiver, "attempt": state["attempt"],
             "phase": state["phase"], "summary": summary, "artifacts": list(artifacts)}
    state["messages"].append(event)
    save(run / "state.json", state)
    print(f"{kind:18} {sender} -> {receiver}: {summary}", flush=True)


@contextmanager
def locked(run):
    # OS lock is released if a coordinator is interrupted or killed.
    with (run / ".runner.lock").open("a+b") as lock:
        lock.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def baseline_fingerprint(run):
    contents = {p.relative_to(run).as_posix(): p.read_bytes().replace(b"\r\n", b"\n").hex()
                for p in sorted((run / "baseline").rglob("*"))
                if p.is_file() and "__pycache__" not in p.parts}
    if (run / "observation.json").exists():
        contents["observation"] = read(run / "observation.json")
    if (run / "file-input.json").exists():
        contents["file-input"] = read(run / "file-input.json")
    return digest(contents)


def dependency_ready(task_id, tasks, context_hash):
    marker = RUNS / "approved" / (task_id + ".json")
    if not marker.exists():
        return False
    data = read(marker)
    return data["task_hash"] == digest(tasks[task_id]) and data["context_hash"] == context_hash


def initialize(run, task, *, captured=False, queued=True):
    validate_task(task)
    context = shared()
    if not captured:
        if task["kind"] == "file-change":
            import file_task
            file_task.prepare(run, task)
        else:
            case, = read(ROOT / task["correction"])
            held = read(ROOT / task["heldout"])
            if not held:
                raise ValueError("Search backlog task requires a held-out rewording")
            search_task.capture(run, case, held, task["base"])
    state = {"task": task, "task_hash": digest(task), "queued": queued, "context_version": context["version"],
             "context_hash": context["hash"], "baseline_hash": baseline_fingerprint(run),
             "phase": "planner", "status": "READY", "attempt": 1, "feedback": [], "messages": []}
    save(run / "context.json", context)
    if task["kind"] == "search-correction" and read(run / "observation.json")["passed"]:
        state.update(phase="done", status="ALREADY_PASSING")
    log(run, state, "INTAKE", "backlog", "orchestrator", task["title"])
    return state


def guard(run, state):
    current = shared()
    frozen = read(run / "context.json")
    if (current["hash"] != state["context_hash"] or frozen["hash"] != current["hash"]
            or frozen["version"] != state["context_version"] or current["version"] != frozen["version"]
            or digest(frozen["documents"]) != state["context_hash"]
            or digest(state["task"]) != state["task_hash"]):
        raise ValueError("STALE_CONTEXT: start a fresh run against the updated work order")
    if state["queued"]:
        tasks = backlog()
        task = state["task"]
        if digest(tasks.get(task["id"])) != state["task_hash"]:
            raise ValueError("STALE_CONTEXT: backlog work order changed")
        if task["kind"] == "search-correction" and any(
                read(ROOT / task[key]) != read(run / "baseline" / name)
                for key, name in (("correction", "correction.json"), ("heldout", "heldout.json"))):
            raise ValueError("Frozen search answers differ from the queued task")
        if not all(dependency_ready(dep, tasks, state["context_hash"]) for dep in task["depends_on"]):
            raise ValueError("A required predecessor has no current approval")
    if baseline_fingerprint(run) != state["baseline_hash"]:
        raise ValueError("Frozen baseline or expected answers changed")


def inputs(run, task):
    if task["kind"] == "file-change":
        import file_task
        return file_task.inputs(run, task)
    observation = read(run / "observation.json")
    case = observation["expected"]
    target = [w for w in read(run / "baseline/windows.json") if search_task.passes(w, case)]
    result = {"path": "search.py", "source": (run / "baseline/search.py").read_text(encoding="utf-8"),
            "correction": case, "actual_top": observation["actual"], "matching_target_windows": target}
    if task.get("proposal_ref"):
        ref = task["proposal_ref"]
        if not re.fullmatch(r"[a-f0-9]{40}", ref):
            raise ValueError("An initial proposal must use a pinned Git commit")
        result["existing_proposal"] = subprocess.check_output(
            ["git", "show", f"{ref}:search.py"], cwd=ROOT).decode("utf-8")
    if task.get("instructions"):
        result["instructions"] = task["instructions"]
    return result


def receipt(run, state, folder):
    role = folder.name
    accepted = read(folder / "handoff.json")
    call = (run / accepted["invocation"]).resolve()
    if call.parent != folder.resolve():
        raise ValueError("Invocation outside its assigned stage")
    invocation = read(call / "invocation.json")
    request = read(call / "request.json")
    packet = request["packet"]
    reply = read(call / "response.txt")
    if (accepted["result"] != reply or accepted["result_hash"] != digest(reply)
            or digest(packet) != accepted["input_hash"] or request["assignment"] != role
            or invocation["role"] != role or invocation["status"] != "SUCCEEDED"
            or accepted["session"] != (invocation.get("session_id") or invocation["invocation_id"])
            or any(record.get(key) != value for record in (invocation, packet)
                   for key, value in (("task_id", state["task"]["id"]),
                                      ("context_hash", state["context_hash"]),
                                      ("context_version", state["context_version"])))):
        raise ValueError(f"Invalid {role} handoff or invocation evidence")
    production_agents.validate(role, reply)
    return accepted


def handoff(run, state, role, payload, folder):
    context = read(run / "context.json")["documents"]
    packet = {"task_id": state["task"]["id"], "title": state["task"]["title"],
              "context_version": state["context_version"], "context_hash": state["context_hash"],
              "context": context["CONTEXT.md"], "rules": context["AGENTS.md"],
              "decisions": context["brain/decisions.md"], "role": context[f"brain/roles/{role}.md"],
              "guardian": context[f"brain/guardians/{role}.md"], "inputs": payload}
    folder.mkdir(parents=True, exist_ok=True)
    checkpoint = folder / "handoff.json"
    fingerprint = digest(packet)
    if checkpoint.exists():
        output = receipt(run, state, folder)
        if output["input_hash"] != fingerprint or digest(output["result"]) != output["result_hash"]:
            raise ValueError("Handoff does not match its frozen inputs or result")
        return production_agents.validate(role, output["result"])
    log(run, state, "GUARDIAN_PASS", "guardian", role, "Preflight checked context, dependency and scope")
    log(run, state, "TASK_ASSIGNMENT", "orchestrator", role, state["task"]["title"])
    # Retain interrupted calls as evidence; every new call starts a fresh process.
    call = folder / f"call-{uuid4().hex[:12]}"
    call.mkdir()
    result = production_agents.invoke(role, packet, call)
    guard(run, state)
    result = production_agents.validate(role, result)
    provenance = read(call / "invocation.json")
    if provenance["status"] != "SUCCEEDED" or provenance["role"] != role:
        raise ValueError("Missing successful role invocation")
    if role == "reviewer":
        engineer = receipt(run, state, folder.parent / "engineer")
        if engineer["session"] == (provenance.get("session_id") or provenance["invocation_id"]):
            raise ValueError("Engineer cannot approve its own session")
    output = {"input_hash": fingerprint, "result_hash": digest(result), "result": result,
              "invocation": call.relative_to(run).as_posix(),
              "session": provenance.get("session_id") or provenance["invocation_id"]}
    save(checkpoint, output)
    receipt(run, state, folder)
    log(run, state, "GUARDIAN_PASS", "guardian", "orchestrator", f"{role} returned a valid handoff",
        [checkpoint.relative_to(run).as_posix()])
    return result


def qa(run, task, original, proposed, attempt):
    if task["kind"] == "file-change":
        import file_task
        return file_task.test(run, task, proposed, attempt)
    return search_task.evaluate_candidate(run, original, proposed, task["allowed_paths"], attempt)


def repair(run, state, feedback):
    state["feedback"].extend(note for note in feedback if note not in state["feedback"])
    if state["attempt"] >= state["task"]["max_attempts"]:
        state.update(phase="done", status="BLOCKED")
        log(run, state, "ESCALATION", "orchestrator", "owner", "Attempt limit reached: " + " | ".join(feedback))
    else:
        log(run, state, "CHANGES_REQUESTED", "orchestrator", "engineer", " | ".join(feedback))
        state.update(phase="engineer", attempt=state["attempt"] + 1, status="REPAIR")
        save(run / "state.json", state)


def run_stages(run, state):
    task = state["task"]
    while state["phase"] != "done":
        guard(run, state)
        phase = state["phase"]
        payload = inputs(run, task)
        attempt = run / "attempts" / str(state["attempt"])
        if phase == "planner":
            handoff(run, state, "planner", payload, run / "planner")
            state.update(phase="engineer", status="ASSIGNED")
        else:
            payload["work_order"] = receipt(run, state, run / "planner")["result"]
            if phase == "engineer":
                payload["repair_feedback"] = state["feedback"]
                if state["attempt"] > 1:
                    previous = attempt.parent / str(state["attempt"] - 1) / "engineer"
                    payload["previous_candidate"] = receipt(run, state, previous)["result"]["source"]
                result = handoff(run, state, "engineer", payload, attempt / "engineer")
                if result["source"] == payload["source"]:
                    repair(run, state, ["Candidate left the authorized source unchanged"])
                    continue
                state.update(phase="reviewer", status="UNDER_REVIEW", candidate_hash=digest(result["source"]))
            else:
                proposal = receipt(run, state, attempt / "engineer")["result"]
                if digest(proposal["source"]) != state["candidate_hash"]:
                    raise ValueError("Candidate changed after engineering handoff")
                if phase == "reviewer":
                    payload["proposal"] = proposal
                    result = handoff(run, state, "reviewer", payload, attempt / "reviewer")
                    log(run, state, "REVIEW", "reviewer", "orchestrator", result["verdict"])
                    if result["verdict"] == "REQUEST_CHANGES":
                        repair(run, state, result["findings"])
                        continue
                    state.update(phase="qa", status="TESTING", review_hash=digest(result))
                elif phase == "qa":
                    review = receipt(run, state, attempt / "reviewer")["result"]
                    if review["verdict"] != "APPROVE" or digest(review) != state["review_hash"]:
                        raise ValueError("QA requires approval for the current candidate")
                    report = qa(run, task, payload["source"], proposal["source"], attempt)
                    guard(run, state)
                    log(run, state, "TEST_RESULT", "qa", "orchestrator",
                        "PASS" if report["verified"] else "FAIL", [(attempt / "verification.json").relative_to(run).as_posix()])
                    if not report["verified"]:
                        after = report.get("after", {})
                        if isinstance(after, dict):
                            failed = [name for name, suite in after.items() if suite.get("exit") != 0]
                        else:
                            failed = [" ".join(row["argv"]) for row in after if row.get("exit") != 0]
                        feedback = "QA rejected the candidate. Failed checks: " + ", ".join(failed)
                        if report.get("error"):
                            feedback += ". " + report["error"]
                        repair(run, state, [feedback])
                        continue
                    release = {"task": task["id"], "context_version": state["context_version"],
                               "context_hash": state["context_hash"], "task_hash": state["task_hash"],
                               "attempt": state["attempt"], "candidate_hash": state["candidate_hash"],
                               "review_hash": state["review_hash"], "verification_hash": digest(report),
                               "patch": (attempt / "candidate.diff").relative_to(run).as_posix(),
                               "patch_sha256": hashlib.sha256((attempt / "candidate.diff").read_bytes().replace(b"\r\n", b"\n")).hexdigest(),
                               "destination": "human PR review"}
                    save(run / "release.json", release)
                    (RUNS / "approved").mkdir(parents=True, exist_ok=True)
                    save(RUNS / "approved" / (task["id"] + ".json"), release)
                    state.update(phase="done", status="READY_FOR_PR")
                    log(run, state, "RELEASE_HANDOFF", "orchestrator", "owner",
                        "Independently approved and tested candidate ready for PR", ["release.json", release["patch"]])
                else:
                    raise ValueError("Unknown task phase " + phase)
        save(run / "state.json", state)
    return 0 if state["status"] in ("READY_FOR_PR", "ALREADY_PASSING") else 1


def drive(run, state):
    try:
        guard(run, state)
        return run_stages(run, state)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        state["status"] = "STALE_CONTEXT" if "STALE_CONTEXT" in str(error) else "INTERRUPTED"
        log(run, state, "BLOCKER", "orchestrator", "owner", str(error))
        return 1


def run_correction(run, case, heldout, agent):
    task = {"id": "editor-" + uuid4().hex[:12], "kind": "search-correction",
            "title": "Repair an editor-reported search miss", "base": "captured working source",
            "allowed_paths": ["search.py"], "depends_on": [], "max_attempts": 3}
    if agent:
        os.environ["TAKEFINDER_AGENT"] = json.dumps(agent)
    with locked(run):
        return drive(run, initialize(run, task, captured=True, queued=False))


def replay(run, *, integrate=False):
    """Re-execute QA for a recorded review. No agent or model is invoked."""
    state = read(run / "state.json")
    guard(run, state)
    released = read(run / "release.json")
    attempt = run / "attempts" / str(released["attempt"])
    receipt(run, state, run / "planner")
    engineer = receipt(run, state, attempt / "engineer")
    reviewer = receipt(run, state, attempt / "reviewer")
    proposed = engineer["result"]["source"]
    reviewed = reviewer["result"]
    report = read(attempt / "verification.json")
    task = state["task"]
    review_request = read(run / reviewer["invocation"] / "request.json")["packet"]["inputs"]
    if task["kind"] == "search-correction" and state["queued"] and task.get("base"):
        for name in search_task.INPUTS:
            original = subprocess.check_output(["git", "show", f"{task['base']}:{name}"], cwd=ROOT)
            frozen = (run / "baseline" / name).read_bytes()
            if original.replace(b"\r\n", b"\n") != frozen.replace(b"\r\n", b"\n"):
                raise ValueError("Captured baseline differs from pinned Git object: " + name)
    if (state["status"] != "READY_FOR_PR" or reviewed["verdict"] != "APPROVE"
            or engineer["session"] == reviewer["session"]
            or review_request["proposal"] != engineer["result"]
            or released["context_hash"] != state["context_hash"] or released["task_hash"] != state["task_hash"]
            or digest(proposed) != released["candidate_hash"] or digest(reviewed) != released["review_hash"]
            or digest(report) != released["verification_hash"] or not report["verified"]):
        raise ValueError("Recorded review, candidate or QA does not match the release handoff")
    for event in state["messages"]:
        print(f"{event['type']:18} {event['from']} -> {event['to']}: {event['summary']}")
    with tempfile.TemporaryDirectory() as scratch:
        check = qa(run, task, inputs(run, task)["source"], proposed, Path(scratch))
        patch = (Path(scratch) / "candidate.diff").read_bytes().replace(b"\r\n", b"\n")
        recorded = (run / released["patch"]).read_bytes().replace(b"\r\n", b"\n")
        if (not check["verified"] or patch != recorded
                or hashlib.sha256(patch).hexdigest() != released["patch_sha256"]):
            raise ValueError("Recorded candidate failed offline reproduction")
    target = ROOT / task["allowed_paths"][0]
    if target.is_symlink() or not target.resolve().is_relative_to(ROOT.resolve()):
        raise ValueError("Release target must be a regular file inside the checkout")
    shipped = target.read_text(encoding="utf-8")
    if integrate and shipped != proposed.replace("\r\n", "\n"):
        initial = inputs(run, task)
        known_sources = [initial["source"], initial.get("existing_proposal", initial["source"])]
        if not any(shipped == source.replace("\r\n", "\n") for source in known_sources):
            raise ValueError("Checkout file differs from both the task base and its pinned proposal")
        changes = subprocess.check_output(["git", "status", "--porcelain", "--", task["allowed_paths"][0]], cwd=ROOT)
        if changes:
            raise ValueError("Release target has uncommitted changes")
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as temp:
            staged = Path(temp.name)
            temp.write(proposed.encode("utf-8"))
        try:
            staged.chmod(stat.S_IMODE(target.stat().st_mode))
            os.replace(staged, target)
        finally:
            staged.unlink(missing_ok=True)
        shipped = target.read_text(encoding="utf-8")
    if shipped != proposed.replace("\r\n", "\n"):
        raise ValueError("Shipped source differs from the reviewed and tested source")
    if task["kind"] == "search-correction":
        for label in ("before", "after"):
            print(label.upper())
            for name, result in check[label].items():
                print(f"  {name}  " + "\n    ".join(result["output"]))
    print("Reviewed diff:", released["patch"], "| SHA-256:", released["patch_sha256"])
    print("VERIFIED: shipped source, reviewed candidate, diff and independently re-executed tests agree.")
    return 0


def cli(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    start = commands.add_parser("run")
    start.add_argument("task", nargs="?", help="task ID; defaults to the first ready work order")
    start.add_argument("--out", type=Path, help="new run directory")
    for action in ("resume", "status", "replay-run", "apply-run"):
        commands.add_parser(action).add_argument("directory", type=Path)
    args = parser.parse_args(argv)
    if args.action == "run":
        tasks = backlog()
        context_hash = shared()["hash"]
        task = tasks.get(args.task) if args.task else next((t for t in tasks.values()
            if not dependency_ready(t["id"], tasks, context_hash)
            and all(dependency_ready(dep, tasks, context_hash) for dep in t["depends_on"])), None)
        if not task:
            raise ValueError("No matching ready task")
        if not all(dependency_ready(dep, tasks, context_hash) for dep in task["depends_on"]):
            raise ValueError("Task dependencies have not passed")
        directory = (args.out or RUNS / (task["id"] + "-" + uuid4().hex[:8])).resolve()
        directory.mkdir(parents=True, exist_ok=False)
        print("Run directory:", directory, flush=True)
        with locked(directory):
            return drive(directory, initialize(directory, task))
    directory = args.directory.resolve()
    if args.action in ("replay-run", "apply-run"):
        return replay(directory, integrate=args.action == "apply-run")
    if args.action == "status":
        state = read(directory / "state.json")
        print(f"{state['task']['id']} {state['status']} | phase {state['phase']} | attempt {state['attempt']}")
        return 0
    with locked(directory):
        return drive(directory, read(directory / "state.json"))
