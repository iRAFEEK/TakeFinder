"""Isolated verifier for a backlog task that changes one tracked UTF-8 text file."""
import difflib
import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath, PureWindowsPath
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent


def _path(name):
    if not isinstance(name, str):
        raise ValueError("A repository path must be text")
    path = PurePosixPath(name)
    if (not name or str(path) != name or path.is_absolute() or "\\" in name
            or any(c in name for c in ':\t\r\n\0') or not path.parts
            or any(p in (".", "..") or p.lower() == ".git" or p.endswith((" ", "."))
                   or PureWindowsPath(p).is_reserved() for p in path.parts)):
        raise ValueError(f"Unsafe repository path: {name!r}")
    return path


def _spec(task):
    paths = task["allowed_paths"]
    if not isinstance(paths, list) or len(paths) != 1:
        raise ValueError("file-change requires exactly one allowed path")
    path = str(_path(paths[0]))
    base = task["base"]
    if not isinstance(base, str) or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", base):
        raise ValueError("file-change requires a full Git commit ID")
    checks = task["checks"]
    if not isinstance(checks, list) or not checks:
        raise ValueError("file-change needs at least one check")
    for argv in checks:
        if (not isinstance(argv, list) or not argv or not all(isinstance(arg, str) for arg in argv)
                or not argv[0].strip() or any("\0" in arg for arg in argv)):
            raise ValueError("Each check must be a nonempty argument list")
    instructions = task["instructions"]
    if not isinstance(instructions, str) or not instructions.strip():
        raise ValueError("file-change requires task instructions")
    return {"base": base, "path": path, "instructions": instructions, "checks": checks}


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _archive_hash(path):
    with path.open("rb") as stream:
        digest = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _save(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def prepare(run, task):
    spec = _spec(task)
    base = spec["base"]
    commit = subprocess.check_output(["git", "rev-parse", "--verify", base + "^{commit}"], cwd=ROOT)
    if commit.decode().strip() != base:
        raise ValueError("The task base must identify a commit directly")
    entry = subprocess.check_output(["git", "--literal-pathspecs", "ls-tree", "-z", base,
                                     "--", spec["path"]], cwd=ROOT)
    if not entry.startswith((b"100644 blob ", b"100755 blob ")):
        raise ValueError("The allowed path must be an existing regular file at the task base")
    run.mkdir(parents=True, exist_ok=True)
    archive = run / "file-base.zip"
    subprocess.run(["git", "archive", "--format=zip", "--output", str(archive.resolve()), base],
                   cwd=ROOT, check=True)
    with ZipFile(archive) as snapshot:
        try:
            content = snapshot.read(spec["path"])
            content.decode("utf-8")
            if b"\0" in content:
                raise ValueError("The allowed file contains binary data")
        except (KeyError, UnicodeDecodeError) as error:
            raise ValueError("The allowed path must be UTF-8 text present in the Git archive") from error
    _save(run / "file-input.json", {"spec": spec, "archive_sha256": _archive_hash(archive)})


def _frozen(run, task):
    record = json.loads((run / "file-input.json").read_text(encoding="utf-8"))
    archive = run / "file-base.zip"
    if _spec(task) != record["spec"] or _archive_hash(archive) != record["archive_sha256"]:
        raise ValueError("File task or base snapshot changed after assignment")
    return record


def inputs(run, task):
    spec = _frozen(run, task)["spec"]
    with ZipFile(run / "file-base.zip") as snapshot:
        source = snapshot.read(spec["path"]).decode("utf-8")
    return {"path": spec["path"], "source": source, "instructions": spec["instructions"]}


def _extract(snapshot, directory):
    for member in snapshot.infolist():
        dest = directory / _path(member.filename.rstrip("/"))
        mode = member.external_attr >> 16
        if stat.S_ISLNK(mode):
            raise ValueError(f"File task snapshot contains an unsupported symlink: {member.filename}")
        if member.is_dir():
            dest.mkdir(parents=True, exist_ok=True)
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        with snapshot.open(member) as source, dest.open("xb") as target:
            shutil.copyfileobj(source, target)
        if mode & 0o111:
            dest.chmod(dest.stat().st_mode | 0o111)


def _test_environment(private_home):
    private_home.mkdir()
    allowed = {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC"}
    env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
    for name in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TMPDIR", "TMP", "TEMP"):
        env[name] = str(private_home)
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1", PYTHONUTF8="1",
               PYTHONIOENCODING="utf-8", PYTHONHASHSEED="0", LC_ALL="C", TZ="UTC")
    return env


def _output(data, directory):
    # Keep the transcript readable on another OS and across fresh temporary checkouts.
    return (data.decode("utf-8", "replace").replace("\r\n", "\n")
            .replace(str(directory), "<worktree>").replace(directory.as_posix(), "<worktree>"))


def _changed_inputs(directory, frozen):
    changed = []
    for relative, expected in frozen.items():
        path = directory / relative
        try:
            if (not path.is_file() or path.is_symlink() or path.resolve() != path
                    or _archive_hash(path) != expected):
                changed.append(relative)
        except OSError:
            changed.append(relative)
    return changed


def _run_checks(directory, checks, frozen, private_home):
    env = _test_environment(private_home)
    for name in frozen:
        path = directory / name
        path.chmod(path.stat().st_mode & ~0o222)
    results = []
    for argv in checks:
        command = [sys.executable, *argv[1:]] if argv[0] in ("python", "python3") else argv
        try:
            proc = subprocess.run(command, cwd=directory, capture_output=True, timeout=60, env=env)
            result = {"exit": proc.returncode, "stdout": _output(proc.stdout, directory),
                      "stderr": _output(proc.stderr, directory)}
        except subprocess.TimeoutExpired as error:
            result = {"exit": None, "error": "Timed out after 60 seconds",
                      "stdout": _output(error.stdout or b"", directory),
                      "stderr": _output(error.stderr or b"", directory)}
        except OSError as error:
            result = {"exit": None, "error": f"Could not launch {argv[0]} (errno {error.errno})"}
        results.append({"argv": argv, **result})
        changed = _changed_inputs(directory, frozen)
        if changed:
            results[-1]["changed_inputs"] = changed
            break
    return results


def _patch(path, original, candidate):
    lines = difflib.unified_diff(io.StringIO(original).readlines(),
                                 io.StringIO(candidate).readlines(), "a/" + path, "b/" + path)
    result = []
    for line in lines:
        result.append(line)
        if not line.endswith("\n"):
            result.append("\n\\ No newline at end of file\n")
    return "".join(result).encode("utf-8")


def test(run, task, source, attempt_dir):
    record = _frozen(run, task)
    spec = record["spec"]
    path = spec["path"]
    candidate = source.encode("utf-8")
    if b"\0" in candidate:
        raise ValueError("A file-change candidate must be UTF-8 text")
    attempt_dir.mkdir(parents=True, exist_ok=True)
    with ZipFile(run / "file-base.zip") as snapshot, tempfile.TemporaryDirectory() as temp:
        original = snapshot.read(path)
        diff = _patch(path, original.decode("utf-8"), source)
        (attempt_dir / "candidate.diff").write_bytes(diff)
        scratch = Path(temp).resolve()
        before_tree, after_tree = scratch / "original", scratch / "candidate"
        _extract(snapshot, before_tree)
        shutil.copytree(before_tree, after_tree)
        if diff:
            env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
            env["GIT_CEILING_DIRECTORIES"] = str(after_tree.parent)
            proc = subprocess.run(["git", "-c", "core.autocrlf=false", "apply", "--whitespace=nowarn", "-"],
                                  cwd=after_tree, input=diff, capture_output=True, env=env)
            if proc.returncode or (after_tree / path).read_bytes() != candidate:
                raise ValueError("The generated diff did not reproduce the candidate in isolation")
        fixed = {member.filename: _sha(snapshot.read(member)) for member in snapshot.infolist()
                 if not member.is_dir()}
        proposed = {**fixed, path: _sha(candidate)}
        before = _run_checks(before_tree, spec["checks"], fixed, scratch / "base-home")
        after = _run_checks(after_tree, spec["checks"], proposed, scratch / "candidate-home")
    _frozen(run, task)
    intact = all("changed_inputs" not in check for check in before + after)
    report = {"base": spec["base"], "path": path, "archive_sha256": record["archive_sha256"],
              "source_sha256": _sha(original), "candidate_sha256": _sha(candidate),
              "patch_sha256": _sha(diff), "before": before, "after": after,
              "verified": bool(diff) and intact and all(check["exit"] == 0 for check in after)}
    _save(attempt_dir / "verification.json", report)
    return report
