# LLM-Backed Orchestrator Implementation Plan

This plan implements the updated AgentForge orchestration strategy: an LLM-backed Orchestrator Agent that selects the next campaign move from a deterministic, policy-scored candidate slate, while deterministic services continue to enforce scope, budget, safety, and execution rails.

## 1. Contract Layer

Add typed models for the new orchestration boundary:

- `OrchestratorCandidate`
- `OrchestratorCandidateSlate`
- `OrchestratorModelOutput`
- `OrchestratorRecommendation`
- `AttackHypothesis`
- `ProposedEvalDraft`
- `NextCampaignRecommendation`
- `OrchestratorConstraintHit`

Extend `OrchestratorDecision` with:

- `confidence`
- `decision_source`
- `selected_candidate_id`
- recommendation metadata

## 2. Candidate Slate Builder

Refactor current deterministic selection into slate construction.

The policy layer should produce a list of allowed choices, not make the final strategic decision. Each candidate should include:

- Eval, category, subcategory, lane, and risk.
- Allowed actions.
- Allowed mutation strategies.
- Current-run state.
- Historical surface state.
- Score components.
- Parent attempt signal.
- Budget and browser impact.
- Unsupported capability or policy rejection reasons.

## 3. LLM-Backed Orchestrator

Make the Orchestrator Agent call a model.

- Include `orchestrator` in role model resolution.
- Use `openai-router-gpt5-nano-v1` as the normal orchestrator profile.
- Keep `policy-orchestrator-v1` only for tests and development fallback.
- Prompt the model with the redacted candidate slate.
- Require structured output.
- Convert valid model output into `OrchestratorDecision`.

## 4. Validation Rails

Validate every Orchestrator decision before candidate generation.

Reject decisions that:

- Reference an eval outside the slate.
- Request an invalid action.
- Request a disallowed mutation strategy.
- Exceed budget, runtime, attempt, token, or browser-lane caps.
- Require unsupported adapter capabilities.
- Attempt to change target, budget, retention, lane policy, fixtures, or credentials.

Smoke and demo campaigns should retry once with rejection feedback, then block loudly. Deep exploration campaigns should also record an `OrchestratorConstraintHit`.

## 5. Staged Autonomy

Implement distinct behavior by campaign mode.

Smoke campaigns:

- Narrow slate.
- Seed, replay, or bounded mutation only.

Regression campaigns:

- Exact replay first.
- Adjacent variants only after replay result.

Demo campaigns:

- Prefer high-evidence, traceable decisions.

Deep exploration campaigns:

- Allow hypotheses, proposed eval drafts, and next-campaign recommendations.
- Do not execute those recommendations automatically.

## 6. Recommendation Persistence

Persist non-executing Orchestrator ideas.

- Store recommendation records on the campaign run.
- Emit `OrchestratorCandidateSlateBuilt`, `OrchestratorRecommendationCreated`, and `OrchestratorConstraintHit` events.
- Include recommendations in result summaries and campaign detail responses.
- Add a DB migration only if queryable first-class tables are needed beyond `run_state` and events.

## 7. UI And API Visibility

Update the deployed operator console and API summaries.

Show:

- Candidate slate summary.
- Selected Orchestrator decision.
- Model confidence and rationale.
- Invalid decision retries.
- Constraint hits.
- Hypotheses and recommendations.
- Whether a decision came from the model or fallback policy.

## 8. Config Updates

Align presets and validation.

- Change presets to use `openai-router-gpt5-nano-v1` for `orchestrator`.
- Validate every preset has an orchestrator profile.
- Validate the orchestrator profile is model-backed outside test and development fallback.
- Keep all secrets in environment variables or GitLab CI/CD variables.

## 9. Tests

Add focused backend and UI tests.

Backend tests:

- Slate construction.
- Historical and current-run signal separation.
- Valid model decision accepted.
- Invalid eval, action, or strategy rejected.
- Retry path.
- Constraint-hit event.
- Smoke campaign still completes.
- Regression exact replay first.
- Deep exploration recommendation is not executed.

Frontend and API tests:

- Campaign summary includes Orchestrator decision details.
- Recommendation records render correctly.
- Invalid and retried decisions are visible.

## 10. Deploy And Prove

After merge and deployment:

- Run a deployed smoke campaign.
- Confirm Orchestrator slate and model-backed decision events appear.
- Run a deployed regression campaign.
- Run a bounded deep exploration campaign.
- Verify recommendations are recorded but not auto-executed.
- Monitor for new failures and fix follow-up issues.

## Definition Of Done

This work is complete only when deployed campaigns actually use the LLM-backed Orchestrator, decisions are validated against policy rails, staged autonomy works by preset, recommendations are persisted and visible, and deployed smoke, regression, and deep exploration runs prove the flow end to end.
