# TakeFinder

TakeFinder ranks timestamped windows from an offline video index. An editor describes what was visible or said, and the first hit should land within two seconds of the intended moment. The product team owns the player and indexing on `product`. Maaz owns the software factory on `factory`.

## Run the 90-second factory demo

From a Git checkout of this PR, run:

```sh
python3 factory.py replay
```

Use `python factory.py replay` on Windows when Python 3 is installed as `python`. Replay needs Git, Python 3.10+ and the checkout history. It reads the recorded agent handoffs, reapplies the reviewed patch in a temporary working copy and runs QA again. It finishes with `VERIFIED` only if the shipped source matches the reviewed and tested source. Replay works offline.

1. **Show the miss.** The editor asked for the empty desk and excluded the red notebook. The baseline returned `take1.mp4` at 2s instead of `take2.mp4` at 4s. [Observed result](demo/factory-run/observation.json)
2. **Follow the work order.** Show the shared context version, the planner's acceptance criteria, the engineer's submission and the independent review decision in the [task history](demo/factory-run/state.json). The manager assigns each role and returns rejected work with feedback.
3. **Show the result.** The replay prints the original two cases, the correction and the withheld wording before and after repair. Open the relative patch path printed in the release handoff to see the exact source change. [Release record](demo/factory-run/release.json)

TF-001 reached approval on attempt two of its final run. The reviewer caught a whitespace regression in the first candidate. The manager handed that finding back to engineering, a fresh reviewer accepted the repair, and QA passed all four fixed cases. Both new queries moved from `take1.mp4` at 2s to `take2.mp4` at 4s. [Reviewer finding](demo/factory-run/attempts/1/reviewer/handoff.json) · [Accepted patch](demo/factory-run/attempts/2/candidate.diff) · [Executed checks](demo/factory-run/attempts/2/verification.json)

Two earlier work orders reached their repair limit and produced no release. Their reviews exposed ambiguity around spoken negation and apostrophes. The final work order specifies a single trailing object exclusion and ASCII double quotes for literal speech. The editor and held-out answers stayed fixed through all runs. [Initial escalation](demo/initial-run.json) · [Quote-handling escalation](demo/quote-review-run.json) · [Earlier correction CLI evidence](demo/first-cli-run/)

## Send a task through the live factory

```sh
python3 factory.py run TF-001 --out .factory-runs/live-demo
```

This command starts fresh planner, engineer and reviewer sessions through a signed-in Codex CLI. The result and number of repair attempts can vary. An approved independent review and actual passing QA results are required on every run. The first task starts from the original factory commit and supplies the earlier PR's search proposal as an input.

The runner loads the [backlog](brain/backlog.json), selects a ready task and pins the [project context](CONTEXT.md), [operating rules](AGENTS.md), [decisions](brain/decisions.md), role and guardian files. Those exact shared documents and their digest are recorded in the run. Only task-relevant material goes to each agent. Frozen regression answers and the held-out wording stay with QA.

The planner supplies steps and acceptance criteria. The engineer submits replacement source for the one authorized path. A fresh reviewer examines that exact source and can request changes. QA applies the generated diff in isolation and runs the configured checks. A failed review or check returns feedback to engineering up to the configured attempt limit. Only the accepted candidate receives a release handoff. Human owners retain merge authority.

```sh
python3 factory.py status .factory-runs/live-demo
python3 factory.py resume .factory-runs/live-demo
python3 factory.py apply-run .factory-runs/live-demo
```

Use `resume` after an interrupted run. It checks the saved receipts, context digest and frozen inputs. A changed work order needs a new run. `apply-run` independently rechecks QA and installs the approved file when its checkout target is clean and matches the captured base or pinned proposal. It neither commits nor merges. An attempt-limit escalation requires owner triage and a fresh work order or run.

## Give the factory an editor correction

```sh
python3 factory.py correct "show the empty desk" take2.mp4 4 --held-out "find the empty desk"
```

The CLI records what the working search actually returned in a private run directory. A match ends intake. A miss starts the role handoffs, independent review and verification automatically. Original cases and previously accepted demo cases are retained. The threshold is inclusive. With `--prepare` the CLI only captures the miss and exports its request. A supplied diff can also be checked with `python3 factory.py verify RUN PATCH`; that low-level check carries no independent review approval.

## Assign the next development task

Run `python3 factory.py run` without a task ID to select the first ready backlog item. `depends_on` names required predecessor IDs. The local approval register is keyed by the task and context digests. A new backlog entry can select `search-correction` or `file-change`. For a general single-file task, provide a full base commit SHA, a title, instructions, one tracked UTF-8 path in `allowed_paths`, fixed check commands as argument arrays in `checks`, prerequisites and a repair limit. The same coordinator uses a clean archive of that commit, tests both versions and records command output. Supply trusted project code and test commands. Temporary workspaces isolate files during testing but do not provide an operating-system security boundary.

To use another model, set `TAKEFINDER_AGENT` to a JSON argument array such as `["/path/to/my-role-adapter"]`. The command receives the role, shared context, inputs and response schema on stdin and emits one JSON object on stdout. The default Codex adapter runs separate ephemeral, read-only sessions and records each real session ID. Live generation inherits its provider's connectivity requirements. The product search and recorded replay work locally.

Run the baseline evaluator and factory tests with:

```sh
python3 evaluate.py
python3 -m unittest discover -s tests -v
```
