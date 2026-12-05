# From idea to verified patch

1. Capture the idea, starting Git revision, and an independent acceptance command. The default TakeFinder gate imports an actual MP4 and checks two searches. Supply a project-specific command for release evidence.
2. Ask a planner for observable requirements and failure modes. Save its response before implementation.
3. Give a coding model only the idea, the plan, and explicitly selected source files. It returns proposed file contents. Apply them in a clean disposable checkout. Keep fixture answers and the verifier outside the editable file list.
4. Run the verifier before and after. On failure, send diagnostics back to the builder for at most two further attempts. Keep the last candidate and record failures even if a provider is unavailable.
5. Export the passing diff and machine-readable run report. A successful run produces a local candidate that can be applied to the product branch.

TakeFinder's first scenario imports a generated short video, searches for visible evidence, and checks the resulting seek time. The baseline tests cover compatibility. Record what input modality the run actually verifies.

Anthropic recommends simple composable workflows and environment feedback: https://www.anthropic.com/research/building-effective-agents
StrongDM describes scenarios outside the implementation as a holdout: https://factory.strongdm.ai/
