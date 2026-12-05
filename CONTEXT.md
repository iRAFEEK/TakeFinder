# TakeFinder software factory

Context version: 3.0.0

## Product and ownership

TakeFinder helps a video editor find a remembered moment using a description of what they saw or heard. Search runs offline against a local index. The product contract is `search(query, windows)`, which returns ranked windows. Each window has a clip filename, start and end times in seconds, a visual description and speech.

Maaz owns the software factory on `factory`. The product owner handles the player and indexing on `product`. The 90-second demo follows one real search correction from an editor's report through independent review and executed tests. Use the public sample index for the demo. Keep private footage, private editor logs and credentials out of shared project memory.

## The factory's job

The local runner owns assignment, handoffs, review, testing and repair. It takes a ready task from the backlog and pins its base revision, expected behavior, change scope and shared context. For a search correction, it runs the baseline search and records the actual top result. A passing report needs no repair.

The planner translates a reproduced miss into a work order. The engineer proposes a change to the permitted source. A fresh reviewer independently inspects the proposal against its work order, product contract and privacy constraints. QA applies the candidate in an isolated copy and executes the evaluator. A candidate can go to the owner only after independent approval and passing tests for that same candidate. The owner decides whether to merge the PR.

For each search case, the top result must be the expected clip and its start must be within two seconds of the expected time, inclusive. Preserve earlier cases and use a held-out rewording. Freeze answers before generation. Only the verifier receives the held-out case. Keep observed misses, candidate code, review findings and test evidence in the run record so the next task can start without learning a demo answer.

## Shared project memory

This file carries the product contract and factory mandate. `AGENTS.md` gives the agents their operating rules. `brain/decisions.md` records scope decisions. `brain/backlog.json` supplies task IDs, prerequisites, permitted files and attempt limits. The runner pairs each agent's role with its guardian instructions and supplies the same versioned project context across its sessions.

The durable run record tracks assignments, inputs, outputs, decisions and test results. A context version and content hash bind each handoff to its run. The runner checks that context before dispatch and on return. It routes rejected work back to engineering within the task's attempt limit and records a blocker when it cannot proceed. On restart it uses the saved state and validates its inputs before continuing. The human owner resolves changes to requirements and decides whether to start a new run under updated context.
