# TakeFinder software factory

The factory takes a product goal and produces a tested patch. Its planner, scope checks, repair loop, verification and release packaging are implemented in this directory. The hosted workflow starts Qwen2.5-Coder in llama.cpp on its own runner for inference. Each build gets a separate Git checkout.

## Run from GitHub

Open **Actions → TakeFinder factory → Run workflow**. Choose a target and enter a goal.

| Target | Deliverable | Acceptance gate |
| --- | --- | --- |
| player | A browser interface for the existing local video indexer | Import two videos, search both, filter to one clip, click a result and seek to 4 seconds |
| search | A change to the product's word matcher | Positive and negative morphological examples and the original ranking cases |
| retrieval | A ranking module combining keyword, sentence and image evidence | Stable ordering and isolated cases for each source of evidence |
| prototype | A new standard-library Python tool with JSON input/output | The planner writes its contract, a separate QA call generates examples, and the builder sees the contract and failure feedback |

For player and search, the team maintains the acceptance scenarios. Add scenarios when the goal introduces behavior beyond the current gate. The prototype path generates scenarios per idea. Tests only cover the examples they exercise.

Download **factory-evidence** from the finished job. Each report includes the base revision and baseline, plan, build and verification results. Passing builds export a unified patch. The current runner also applies that patch to a fresh copy of the base and repeats the gate. Failed runs retain diagnostics and stop after at most three build attempts.

## Run locally

For a compatible model server, set FACTORY_MODEL_ENDPOINT to its chat completions endpoint and FACTORY_MODEL to its model name. Set FACTORY_MODEL_TOKEN when the endpoint requires authentication.

```sh
python3 factory/prototype.py "Convert an editor's frame number and integer frame rate to timecode"
python3 factory/run.py "Match singular and plural object names" --agent model --edit search.py --check factory/scenarios/plurals.py
```

Run the prototype in a disposable environment. Its verifier executes newly generated Python. The model adapter gives the builder only the listed source files and never gives it a shell. Hosted jobs have read-only repository permissions. The independent verifier strips provider credentials from the candidate process environment. An isolated checkout keeps changes out of the working project until the patch is applied.

The optional Codex CLI and attached-agent adapters are separate execution modes. The first historical TakeFinder run used an attached agent. Its evidence records that distinction.

## Folder player team

The player job has six role-specific agents using one model endpoint, called sequentially. The product manager defines the outcome. The architect identifies integration constraints. The UX designer hands an interaction brief to the software engineer. The tester runs the browser gate and interprets its observations. A failing check goes back to engineering. A clean replay and release-engineer handoff produce the verified patch. Each role's start, finish and outgoing message appear in the run report. Agent calls end when their work finishes.

The browser gate uses deterministic recognition results to isolate the UI. It exercises the real folder, search and media routes at two widths. Run `.venv/bin/python factory/scenarios/folders.py` to check the same backend with real video inference.
