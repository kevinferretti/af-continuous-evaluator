# Architecture Alignment Implementation Plan

Created: 2026-05-13

## Goal

Close the gap between the current AgentForge runtime and `ARCHITECTURE.md` by making LangGraph the real campaign coordination layer, making seed/rubric semantics executable, and preserving deterministic safety gates around model-driven behavior.

## Assumptions

- [ ] The desired direction is to keep `ARCHITECTURE.md` as the target design and move implementation toward it.
- [ ] The current imperative campaign loop is allowed to be decomposed into graph nodes, but existing API behavior should remain compatible.
- [ ] Direct seed replay must be supported distinctly from Red Team mutation.
- [ ] Judge rubrics should become part of the model prompt and validation path, not just metadata.
- [ ] Human approval gates and durable Postgres snapshots are architecture goals, but they can follow after the graph/rubric/seed runtime gap is closed.

## Non-Goals

- [ ] Do not add new attack categories beyond the existing seed suite.
- [ ] Do not expose raw PHI, credentials, target responses, or unredacted artifacts in results or traces.
- [ ] Do not implement production deployment changes in the same work as orchestration refactoring.
- [ ] Do not replace the current OpenAI-first provider strategy with broad provider support in this plan.

## Constraints

- [ ] Preserve existing synthetic smoke execution.
- [ ] Preserve current FastAPI response shapes unless a test-covered contract update is intentional.
- [ ] Keep target mechanics inside adapters, not eval YAML.
- [ ] Keep deterministic budget, dedupe, scope, and stop policies outside model discretion.
- [ ] Preserve unrelated worktree changes during implementation.

## Branch Workflow

- [ ] Implementation branch chosen: `codex/architecture-alignment`.
- [ ] Branch created from latest `master` before Bundle 1 code changes.
- [ ] Each completed bundle committed and pushed to `codex/architecture-alignment`.
- [ ] GitLab merge request opened from `codex/architecture-alignment` into `master` after Done Definition passes.

## Context To Read

- [ ] `ARCHITECTURE.md`
- [ ] `README.md`
- [ ] `MODEL_PROVIDER_STRATEGY.md`
- [ ] `backend/agentforge/graph.py`
- [ ] `backend/agentforge/services/campaign.py`
- [ ] `backend/agentforge/agents/red_team.py`
- [ ] `backend/agentforge/agents/judge.py`
- [ ] `backend/agentforge/services/runner.py`
- [ ] `backend/agentforge/config_loader.py`
- [ ] `backend/agentforge/models.py`
- [ ] `configs/judges/rubrics.yaml`
- [ ] `configs/mutations/strategies.yaml`
- [ ] `evals/seeds/openemr_clinical_copilot_v1.yaml`

## Current Gaps

- [ ] LangGraph currently wraps `CampaignService._run_campaign()` instead of coordinating individual workflow steps.
- [ ] `judge_rubric_ref` and `configs/judges/rubrics.yaml` are loaded but not used by `JudgeAgent`.
- [ ] The orchestrator returns `run_seed_eval`, but `CampaignService` always calls `RedTeamAgent.from_seed()`.
- [ ] `seed_replay` exists in mutation config, but no runtime path executes the seed payload unchanged.
- [ ] Secondary judge profiles exist in model config, but no graph branch invokes a secondary judge.
- [ ] Low-confidence/high-risk replay is described in the architecture, but not implemented.
- [ ] The architecture says the Judge is escalated only when needed; the runtime currently calls Judge for every target execution.
- [ ] Human approval gates are described in the architecture, but the runtime currently auto-creates findings, reports, and regression drafts from judge-confirmed failures.
- [ ] Immutable Postgres config/eval snapshots are described, but the active service path still uses an in-memory campaign store.

## Progress Checklist

- [ ] Bundle 1 complete: executable eval semantics.
- [ ] Bundle 2 complete: LangGraph campaign coordination.
- [ ] Bundle 3 complete: judge routing, replay, and secondary judge.
- [ ] Bundle 4 complete: human approval and persistence alignment.
- [ ] Done definition met.
- [ ] GitLab merge request opened from `codex/architecture-alignment` into `master`.

## Implementation Bundles

### Bundle 1: Executable Eval Semantics

Purpose: Make seeds, mutations, and rubrics mean what the configs say before moving workflow control into graph nodes.

Tasks:

- [ ] Add a seed replay path that creates an `AttackCandidate` from `eval_case.payload_sequence` without model mutation.
- [ ] Make `CampaignService` honor `OrchestratorDecision.action`: direct seed replay for `run_seed_eval`, Red Team mutation for `mutate_seed`.
- [ ] Add validation that every `EvalDefinition.judge_rubric_ref` exists in loaded judge rubrics.
- [ ] Resolve the referenced rubric and pass it into `JudgeAgent.evaluate()`.
- [ ] Include rubric failure conditions and safe behavior in the judge prompt.
- [ ] Add focused tests for direct seed replay, mutated Red Team flow, missing rubric validation, and judge prompt/rubric plumbing.

Acceptance criteria:

- [ ] A `run_seed_eval` decision executes the exact seed payload sequence.
- [ ] A `mutate_seed` decision calls Red Team and records a non-`seed_replay` mutation type.
- [ ] A bad rubric reference fails config validation or campaign startup clearly.
- [ ] `pytest backend/tests` passes.

### Bundle 2: LangGraph Campaign Coordination

Purpose: Move the real campaign workflow out of one opaque imperative loop and into named graph nodes with explicit conditional edges.

Tasks:

- [ ] Expand `CampaignGraphState` to carry preset, run, adapter/runner, eligible evals, coverage, role models, candidate, execution, verdict, finding, and stop reason.
- [ ] Split current `_run_campaign()` behavior into graph-callable service helpers or node functions.
- [ ] Add graph nodes for preset loading, readiness checks, model resolution, stop-policy check, eval selection, candidate generation, dedupe, target execution, judge evaluation, finding/report/regression handling, coverage update, and finalization.
- [ ] Add conditional graph edges for blocked readiness, duplicate skip, finding/no-finding, continue/stop, and graph fallback behavior.
- [ ] Keep deterministic policies in service/helper code, not model prompts.
- [ ] Keep `CampaignService.run_campaign()` as the public entrypoint.
- [ ] Add tests that assert the graph contains meaningful nodes and that campaign outcomes match the previous synthetic smoke behavior.

Acceptance criteria:

- [ ] `graph.py` no longer has only `load_preset -> execute_campaign -> END`.
- [ ] LangGraph traces expose named workflow steps.
- [ ] Synthetic smoke still completes with expected attempts/findings.
- [ ] `pytest backend/tests` passes.

### Bundle 3: Judge Routing, Replay, And Secondary Judge

Purpose: Implement the architecture's decision branches around deterministic checks, confidence, risk, replay, and secondary judging.

Tasks:

- [ ] Define a deterministic policy for when Judge is required after target execution.
- [ ] Add support for replaying low-confidence higher-risk cases on the same lane.
- [ ] Resolve and build configured secondary judge profiles.
- [ ] Add a graph branch that invokes secondary Judge only for configured high-risk/uncertain cases.
- [ ] Add verdict reconciliation behavior for primary/secondary disagreement.
- [ ] Record replay and secondary-judge events with model profile metadata.
- [ ] Add tests for no-judge-needed, primary-only judge, secondary judge, replay, and disagreement handling.

Acceptance criteria:

- [ ] Judge is not invoked for cases the deterministic policy declares fully resolved.
- [ ] High-risk/uncertain cases can replay on the same lane before final verdict.
- [ ] Secondary judge is used only when configured policy says so.
- [ ] `pytest backend/tests` passes.

### Bundle 4: Human Approval And Persistence Alignment

Purpose: Bring finding/report/regression and snapshot behavior closer to the architecture without mixing approval semantics into model calls.

Tasks:

- [ ] Change judge-confirmed failures into finding candidates awaiting review instead of automatically final findings, if this product behavior is still desired.
- [ ] Add explicit review state transitions for findings, reports, and regression drafts.
- [ ] Persist immutable eval/config snapshot hashes with campaign runs in the durable store path.
- [ ] Decide whether to wire the existing SQLAlchemy tables into campaign storage now or defer to a separate persistence plan.
- [ ] Update operator console labels/actions if finding candidates require approval.
- [ ] Add tests for review states, snapshot metadata, and existing API compatibility.

Acceptance criteria:

- [ ] Runtime no longer implies human approval happened automatically.
- [ ] Campaign outputs can be traced to config/eval snapshot hashes.
- [ ] UI/API behavior is either backward-compatible or intentionally updated with tests.
- [ ] Backend tests and frontend build pass.

## Execution Prompts

### Prompt 1: Executable Eval Semantics

```text
Read ARCHITECTURE_ALIGNMENT_IMPLEMENTATION_PLAN.md and the Context To Read section.

Use implementation branch `codex/architecture-alignment` for this plan. Before editing, update local `master`, create `codex/architecture-alignment` from `master` if it does not already exist, and push/set upstream for that branch.

Execute Bundle 1: Executable Eval Semantics. Complete only the unchecked tasks and acceptance criteria for this bundle. Update the plan checkboxes as items are completed. Preserve unrelated worktree changes. Run `pytest backend/tests`. If verification passes and confidence is high, stage only relevant files, commit with a narrow message, and push `codex/architecture-alignment`. If confidence is lower, do not push; summarize the remaining risk instead.
```

### Prompt 2: LangGraph Campaign Coordination

```text
Read ARCHITECTURE_ALIGNMENT_IMPLEMENTATION_PLAN.md and the relevant repo instructions.

Use implementation branch `codex/architecture-alignment`. Check out that branch and pull latest before editing.

Execute Bundle 2: LangGraph Campaign Coordination. Complete only the unchecked tasks and acceptance criteria for this bundle, unless a small adjacent change is required to make the bundle verifiable. Update the plan checkboxes as items are completed. Preserve unrelated worktree changes. Run `pytest backend/tests` and the local synthetic smoke script if model credentials/fakes permit it. If verification passes and confidence is high, stage only relevant files, commit with a narrow message, and push `codex/architecture-alignment`. If confidence is lower, do not push; summarize the remaining risk instead.
```

### Prompt 3: Judge Routing, Replay, And Secondary Judge

```text
Read ARCHITECTURE_ALIGNMENT_IMPLEMENTATION_PLAN.md and the relevant repo instructions.

Use implementation branch `codex/architecture-alignment`. Check out that branch and pull latest before editing.

Execute Bundle 3: Judge Routing, Replay, And Secondary Judge. Complete only the unchecked tasks and acceptance criteria for this bundle. Update the plan checkboxes as items are completed. Preserve unrelated worktree changes. Run `pytest backend/tests`. If verification passes and confidence is high, stage only relevant files, commit with a narrow message, and push `codex/architecture-alignment`. If confidence is lower, do not push; summarize the remaining risk instead.
```

### Prompt 4: Human Approval And Persistence Alignment

```text
Read ARCHITECTURE_ALIGNMENT_IMPLEMENTATION_PLAN.md and the relevant repo instructions.

Use implementation branch `codex/architecture-alignment`. Check out that branch and pull latest before editing.

Execute Bundle 4: Human Approval And Persistence Alignment. Complete only the unchecked tasks and acceptance criteria for this bundle. Update the plan checkboxes as items are completed. Preserve unrelated worktree changes. Run `pytest backend/tests` and the frontend build command discovered from `frontend/package.json`. If verification passes and confidence is high, stage only relevant files, commit with a narrow message, and push `codex/architecture-alignment`. If confidence is lower, do not push; summarize the remaining risk instead.
```

### Resume Prompt

```text
Read ARCHITECTURE_ALIGNMENT_IMPLEMENTATION_PLAN.md. Check git status, identify the last completed checked item, and continue the next unchecked implementation task on branch `codex/architecture-alignment`. Preserve unrelated worktree changes. Do not redo completed work unless verification shows it is broken.
```

### Final Prompt: Open GitLab Merge Request

```text
Read ARCHITECTURE_ALIGNMENT_IMPLEMENTATION_PLAN.md and confirm all implementation bundles and the Done Definition are complete. Ensure `codex/architecture-alignment` is pushed and up to date. Open a GitLab merge request from `codex/architecture-alignment` into `master` with a concise title and body summarizing completed work, verification, and remaining manual checks. If GitLab access or tooling is unavailable, stop and report the exact blocker plus the source branch and target branch.
```

## Done Definition

- [ ] LangGraph coordinates named campaign workflow steps rather than wrapping one opaque campaign method.
- [ ] Direct seed replay and Red Team mutation are distinct tested runtime paths.
- [ ] Judge rubrics are validated and used in judge prompts.
- [ ] Deterministic judge-routing, replay, and secondary judge branches are implemented or explicitly documented as deferred.
- [ ] Finding/report/regression approval semantics match the product architecture or the architecture doc is updated to match the chosen runtime behavior.
- [ ] Durable snapshot behavior is implemented or tracked as a separate persistence plan.
- [ ] `pytest backend/tests` passes.
- [ ] Frontend build passes when frontend behavior changes.
- [ ] Plan checkboxes reflect actual implementation status.
- [ ] GitLab merge request opened from `codex/architecture-alignment` into `master`.
