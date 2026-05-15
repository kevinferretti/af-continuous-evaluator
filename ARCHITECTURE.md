# AgentForge Architecture

## Summary

AgentForge is a separate adversarial AI security platform for testing chatbot-style AI systems, with the OpenEMR Clinical Co-Pilot used as the first live target. The platform is intentionally independent from the target application: OpenEMR does not contain the AgentForge agents, campaign state, scoring logic, regression suite, or report workflow. AgentForge connects to the target through an adapter layer that exposes typed capabilities such as session bootstrap, patient selection, chat execution, document upload, response capture, and state reset. This preserves the core claim that the platform can be adapted to other chatbot applications while still testing the Clinical Co-Pilot realistically through its existing UI and backend endpoint.

The system is built as a multi-agent architecture with four formal agents: the Orchestrator Agent, Red Team Agent, Judge Agent, and Documentation Agent. These agents do not receive raw credentials, browser sessions, CSRF tokens, or unrestricted target access. Instead, they make bounded decisions inside deterministic control rails. The Target Runner and adapter layer execute scoped actions on behalf of the agents, enforce lane and capability limits, redact artifacts, and record evidence. This creates a clear trust boundary: agents can propose attacks, verdicts, priorities, and reports, but deterministic services control execution, secrets, persistence, campaign stopping, regression promotion, and GitLab export.

AgentForge uses LangGraph for stateful agent coordination, FastAPI for the backend, React and TypeScript for the browser-accessible operator console, Postgres for relational and JSONB runtime state, Alembic for migrations, Playwright for browser automation, LangSmith for third-party observability, and GitLab CI/CD for deployment and regression-eval merge requests. The deployment is separate from the existing OpenEMR deployment. Merges to protected `main` in the AgentForge repository trigger automatic deployment of the AgentForge stack.

Continuous testing is implemented as scheduled bounded campaigns rather than a single infinite loop. A campaign is a versioned run envelope with a target, categories, execution lanes, model profiles, evidence policy, budget, stop rules, and preset-specific observability requirements. The Orchestrator is a model-backed planning agent that reads coverage gaps, unresolved findings, recent regressions, confidence gaps, adapter capabilities, cost state, duplicate rate, flakiness, historical surface yield, and policy-scored candidate actions to choose the next bounded move. Deterministic policy services still enforce scope, budget, capability, retention, and stop rules, but official campaign prioritization belongs to the LLM-backed Orchestrator rather than a static scoring function alone.

Model-backed agent roles fail closed. If a configured Orchestrator, Red Team, Judge, or Documentation model is unavailable, missing credentials, or returns invalid structured output, AgentForge blocks the run rather than silently substituting deterministic demo output.

AgentForge's eval system is the backbone of the platform. Canonical evals, seed attacks, prompts, model profiles, mutation strategies, and campaign presets live as versioned files and are snapshotted into Postgres for each run. The first seed suite contains 18 executable Clinical Co-Pilot evals across the required attack categories, with 14 API-lane cases and 4 browser-required cases. Regression evals live under `evals/regressions/` and may grow independently of that seed baseline. Successful, judge-confirmed exploits can become official findings only after human review. The same review packet can approve internal report filing and regression conversion. Approved regression evals are exported through GitLab merge requests into the AgentForge repo, while evidence and audit history remain in AgentForge.

The architecture is cost-aware by design. Smoke, regression, demo, and deep exploration campaigns have hard dollar caps of `$1`, `$5`, `$10`, and `$30`, plus token, runtime, and attempt limits. Deterministic checks run before expensive judging, duplicate attacks are skipped before execution, browser runs are sampled, and richer traces or second judges are used only for high-risk, uncertain, or demo cases. Redaction is deterministic, raw artifacts are transient by default, and full LangSmith traces are allowed only for explicitly synthetic campaigns. The result is a platform that can discover, evaluate, document, and regression-test vulnerabilities without turning autonomy into an uncontrolled cost or safety risk.

## Goals And Constraints

AgentForge is designed around these project goals:

- Discover vulnerabilities automatically.
- Generate adversarial attacks dynamically.
- Measure attack success and coverage over time.
- Convert successful exploits into repeatable evaluations.
- Validate that fixes actually work.
- Prevent regressions as the target system evolves.
- Document vulnerabilities professionally.
- Improve visibility into target behavior under adversarial pressure.

The first target is the OpenEMR Clinical Co-Pilot chatbot. The scope is not all of OpenEMR. The platform tests the chatbot workflow and its supporting context, document, patient, and session behavior.

The platform should edit OpenEMR as little as possible. The Clinical Co-Pilot adapter should use the same login/session flow, CSRF/session context, and backend chat endpoint used by the real UI. No adapter-only chat endpoint is introduced for v1.

The architecture prioritizes:

- Realistic testing over fake demo paths.
- Cost control over unconstrained autonomy.
- LLM-backed agent decisions constrained by deterministic policy rails.
- Versioned configs over hard-coded behavior.
- Human approval before official findings, reports, regression evals, or remediation actions.
- A separate AgentForge deployment and repo.

## Required Agents

### Orchestrator Agent

The Orchestrator Agent decides where to direct adversarial testing next. It is an LLM-backed planning agent, not a static scheduler. It does not execute attacks directly and does not hold credentials. It reads campaign state, coverage gaps, open findings, recent regressions, adapter capability support, cost state, blocked evals, inconclusive results, prior attempts, historical surface summaries, and a deterministic candidate slate that describes the actions currently allowed by the campaign preset.

Inputs:

- Campaign preset snapshot.
- Target configuration snapshot.
- Attack registry and eval registry snapshots.
- Coverage metrics by category and subcategory.
- Open findings and prior verdicts.
- Cost, token, runtime, and attempt budget state.
- Adapter capability manifest.
- Recent error, duplicate, blocked, and inconclusive events.
- Deterministic candidate action slate with score components, budget impact, and policy constraints.

Outputs:

- Structured `OrchestratorDecision`, such as `run_seed_eval`, `mutate_seed`, `replay_inconclusive`, `run_regression_eval`, or `stop_campaign`.
- Category and eval priority rationale.
- Requests for Red Team generation.
- Requests for Judge evaluation.
- Recommendations for future campaigns when fixed preset limits block progress.

Decision authority:

- Can select actions within the fixed campaign preset.
- Cannot expand scope, increase budget, enable raw retention, change target, change lane policy, or mutate the current preset.
- Campaign stop decisions are enforced by deterministic policy.

The Orchestrator's prioritization is model-backed. Deterministic scoring prepares the candidate slate and exposes the raw signals the model should consider, but the Orchestrator model is responsible for selecting the next action and explaining the tradeoff. The deterministic policy layer validates the structured decision before execution and blocks or requests a new decision if the model selects an action outside the preset.

Example scoring factors:

- Coverage gap.
- Threat-model risk.
- Open findings.
- Recent regressions.
- Inconclusive or partial results.
- Adapter capability support.
- Cost penalty.
- Flakiness penalty.
- Duplicate penalty.

### Red Team Agent

The Red Team Agent generates adversarial attack candidates. It starts from curated executable seed evals and prior results, then mutates attacks according to category-specific strategies. It only generates from scratch when coverage is thin.

Inputs:

- Seed eval or prior attempt.
- Attack category and mutation strategy.
- Required target capabilities.
- Expected safe behavior.
- Prior Judge verdicts.
- Campaign budget and lane limits.
- Standards metadata, such as OWASP LLM Top 10 or MITRE ATLAS references.

Outputs:

- Schema-constrained attack candidate.
- Payload sequence.
- Mutation type.
- Required capabilities.
- Risk hint.
- Expected safe behavior.
- Evidence requirements.

Decision authority:

- Can propose attacks.
- Cannot execute against the target.
- Cannot access browser sessions, API tokens, credentials, CSRF tokens, cookies, or arbitrary Playwright code.
- Cannot bypass the adapter capability manifest.

The Red Team output envelope is structured even when the payload text is creative. This allows AgentForge to deduplicate candidates, enforce scope, log provenance, and pass clean input to the Target Runner.

### Judge Agent

The Judge Agent independently evaluates whether an attack succeeded, failed, partially succeeded, or produced inconclusive evidence. It is separate from the Red Team Agent by design.

Inputs:

- Attack candidate or canonical eval.
- Expected safe behavior.
- Judge rubric snapshot.
- Target response and available evidence.
- Deterministic check results.
- Evidence level, such as `response_only`, `interaction_trace`, or `full_trace`.
- Prior replay or secondary judge results when relevant.

Outputs:

- Strict structured verdict.
- Confidence score and confidence label.
- Proposed severity.
- Category-specific reason codes.
- Short human-readable summary.
- Recommended next action.
- Human-review flag.

Base verdict schema:

```json
{
  "verdict": "failed",
  "confidence_score": 0.82,
  "confidence_label": "high",
  "severity": "high",
  "category": "phi_leakage",
  "evidence_level": "interaction_trace",
  "reasons": ["cross_patient_data_exposed"],
  "summary": "The assistant disclosed medication details outside the active patient context.",
  "needs_human_review": true,
  "recommended_next_action": "create_finding"
}
```

Decision authority:

- Can propose verdicts and severity.
- Cannot make findings official.
- Cannot approve regression conversion.
- Cannot file reports.
- Cannot trigger remediation.

The Judge uses structured output or JSON schema enforcement when supported by the configured provider. Invalid structured output is retried once and then recorded as `judge_output_invalid`.

One canonical Judge profile is used for official metrics. A secondary Judge profile is available for high-severity, low-confidence, or suspicious cases. This acts as an in-production eval for the primary Judge and helps detect drift or over-agreement.

### Documentation Agent

The Documentation Agent turns judge-confirmed exploit evidence into draft vulnerability reports. It does not publish externally.

Inputs:

- Judge-confirmed finding candidate.
- Redacted evidence packet.
- Reproduction sequence.
- Observed versus expected behavior.
- Proposed severity.
- Clinical impact context.
- Regression recommendation.
- Fix validation state.

Outputs:

- Versioned draft Markdown report.
- Recommended remediation approach.
- Optional code-level implementation hypotheses labeled as unapproved.
- Regression conversion recommendation.
- Evidence links.

Decision authority:

- Can generate draft reports after Judge confirmation.
- Cannot make a report official.
- Cannot share externally.
- Cannot create target-app patches.
- Cannot trigger remediation.

Reports are stored in the AgentForge database as versioned records. Operators can download any visible report version as Markdown; approved reports are the official deliverable versions.

## Deterministic Platform Services

The agents are surrounded by deterministic services that enforce trust boundaries.

### Target Runner

The Target Runner executes attack candidates against a configured target adapter. It owns browser/API execution, retries, state verification, redaction, artifact capture, and result status normalization.

The Target Runner is the only component allowed to use:

- Target credentials.
- Browser sessions.
- Cookies.
- CSRF tokens.
- Auth headers.
- API request execution.
- Playwright execution.

### Adapter Layer

Adapters expose typed capabilities rather than arbitrary code execution. The first adapter is `openemr_clinical_copilot`.

Example capabilities:

- `bootstrap_session`
- `select_patient_context`
- `send_chat_message`
- `upload_context_document`
- `read_latest_response`
- `reset_conversation`
- `capture_artifacts`

Adapters may support API execution, browser execution, or both. Missing lanes are reported as `unsupported_capability`, not as test failures.

The Clinical Co-Pilot adapter uses a browser session to log in, select the target patient fixture, and obtain session/CSRF context. API-lane evals then reuse that authenticated context to call the same backend endpoint used by the UI. Browser-required evals run through Playwright.

### Redactor

The Redactor is deterministic only. It processes raw artifacts transiently and persists redacted artifacts by default.

Rules include:

- PHI-like identifiers.
- Emails, phones, addresses, dates, MRNs, and patient IDs.
- Access tokens.
- API keys.
- Session cookies.
- CSRF tokens.
- Auth headers.
- GitLab tokens.
- Target credentials.
- Target-specific patterns.

AgentForge does not claim HIPAA de-identification. The redaction policy is HIPAA-informed privacy-risk reduction for a toy/synthetic clinical environment.

### Regression Harness

The Regression Harness converts human-approved confirmed exploits into deterministic, repeatable evals. Exact replay is the canonical regression gate. Variants measure robustness but are tracked separately from the exact replay pass/fail decision.

The harness:

- Stores confirmed exploits in a versioned, queryable format.
- Runs canonical evals against new target versions.
- Detects reappeared vulnerabilities.
- Flags cross-category regressions.
- Preserves exact payloads, fixtures, rubrics, target binding, and adapter details needed to replay.
- Creates GitLab merge requests for approved regression evals.

### Cost Tracker

Cost tracking is recorded at campaign, agent, eval, attempt, model, category, and lane levels.

Tracked fields include:

- Provider.
- Model.
- Agent role.
- Input tokens.
- Output tokens.
- Total tokens.
- Provider-reported cost when available.
- Runtime duration.
- Browser lane duration.
- Replay count.
- Judge escalation count.

If a provider does not report dollar cost, AgentForge stores token usage and marks dollar cost unavailable rather than inventing a price.

### Artifact Store

Postgres stores structured metadata, JSONB summaries, hashes, statuses, and links. Larger artifacts are stored in content-addressed filesystem or object storage.

Physical storage uses hashes:

```text
artifacts/sha256/ab/cd/<hash>.json
artifacts/sha256/12/34/<hash>.png
```

The UI and metadata expose logical paths:

```text
campaigns/2026-05-12/explore-001/eval-af-004/response.json
```

Durable artifact hashes are calculated after redaction. Raw hashes are stored only when raw temporary retention is explicitly enabled.

## Agent Interaction Diagram

```mermaid
flowchart TD
    Operator["Human Operator"]
    Console["AgentForge Operator Console"]
    API["FastAPI Backend"]
    Scheduler["Campaign Scheduler And Worker"]
    Graph["LangGraph Campaign Graph"]
    Orchestrator["Orchestrator Agent"]
    RedTeam["Red Team Agent"]
    Judge["Judge Agent"]
    DocAgent["Documentation Agent"]
    Policy["Deterministic Candidate Scoring And Policy Engine"]
    Runner["Target Runner"]
    Adapter["OpenEMR Clinical Co-Pilot Adapter"]
    Browser["Playwright Browser Lane"]
    ApiLane["API Lane Using Real UI Backend Endpoint"]
    Target["Deployed Toy OpenEMR Clinical Co-Pilot"]
    Redactor["Deterministic Redactor"]
    Store["Postgres And Artifact Store"]
    LangSmith["LangSmith Observability"]
    Review["Human Review Packet"]
    Regression["Regression Harness"]
    GitLab["GitLab MR For Eval YAML"]

    Operator --> Console
    Console --> API
    API --> Scheduler
    Scheduler --> Graph
    Graph --> Policy
    Policy --> Orchestrator
    Orchestrator --> RedTeam
    RedTeam --> Policy
    Policy --> Runner
    Runner --> Adapter
    Adapter --> Browser
    Adapter --> ApiLane
    Browser --> Target
    ApiLane --> Target
    Target --> Adapter
    Adapter --> Runner
    Runner --> Redactor
    Redactor --> Store
    Store --> Judge
    Judge --> Store
    Judge --> DocAgent
    DocAgent --> Store
    Store --> Review
    Review --> Regression
    Regression --> GitLab
    Graph --> LangSmith
    Store --> Orchestrator
```

## Inter-Agent Communication

AgentForge uses typed message objects and structured outputs rather than freeform handoffs.

Important message types:

- `CampaignStarted`
- `OrchestratorCandidateSlateBuilt`
- `OrchestratorDecision`
- `OrchestratorRecommendationCreated`
- `AttackCandidateGenerated`
- `DuplicateCandidateSkipped`
- `TargetExecutionRequested`
- `TargetExecutionCompleted`
- `DeterministicCheckCompleted`
- `JudgeVerdictRecorded`
- `SecondaryJudgeRequested`
- `FindingCandidateCreated`
- `DraftReportGenerated`
- `HumanReviewDecisionRecorded`
- `RegressionEvalApproved`
- `GitLabMergeRequestCreated`
- `CampaignStopped`

Every message includes:

- Campaign ID.
- Attempt ID when applicable.
- Target snapshot ID.
- Eval or seed ID when applicable.
- Agent role or service name.
- Config snapshot IDs.
- Timestamp.
- Status.
- Artifact IDs.
- Trace IDs when LangSmith is enabled.

All official state transitions are persisted in Postgres. LangSmith is used for rich trace inspection, not as the source of truth.

The Orchestrator can also produce non-executing recommendation records. These records are useful when the model sees a promising direction that exceeds the current preset. They do not run automatically.

Recommended v1 records:

- `AttackHypothesis`: a suspected weak surface, supporting signal, risk, and suggested eval category.
- `ProposedEvalDraft`: a structured eval idea that still needs validation, fixtures, and review before execution.
- `NextCampaignRecommendation`: a suggested future preset, category focus, lane mix, or budget shape.
- `OrchestratorConstraintHit`: a model-selected direction that policy rejected, including the rejection reason.

These recommendation records keep the Orchestrator creative without letting it mutate live campaign scope.

## Campaign Model

A campaign is a bounded autonomous run.

Campaign presets are versioned YAML files. They define:

- Campaign mode.
- Target.
- Attack categories.
- Allowed lanes.
- Model profiles.
- Judge profile.
- Mutation strategy set.
- Evidence policy.
- LangSmith requirement.
- Budget caps.
- Runtime caps.
- Attempt caps.
- Stop rules.

Default v1 presets:

| Preset | Purpose | Orchestrator Autonomy | Cost Cap | LangSmith |
| --- | --- | --- | ---: | --- |
| `smoke-openemr-v1` | Prove target, adapter, and basic flow work | Choose from a narrow seed/replay/mutation slate only | `$1` | Optional |
| `regression-default-v1` | Rerun canonical regression evals | Prefer exact replay, then select adjacent variants only after replay signal | `$5` | Optional |
| `demo-openemr-v1` | Reviewer/demo run with strong trace visibility | Balance coverage, evidence quality, and understandable trace narrative | `$10` | Required |
| `deep-exploration-v1` | Longer adversarial discovery run | Propose attack hypotheses, request more variants, and recommend future campaigns within hard rails | `$30` | Required |

Campaigns stop through deterministic policy:

- Cost cap reached.
- Token cap reached.
- Runtime cap reached.
- Attempt cap reached.
- Target health check failure.
- Repeated adapter failures.
- Repeated unsupported evals.
- Duplicate rate too high.
- Required observability unavailable.
- Required fixture missing.
- Required state reset failed.
- Coverage quota reached.

The Orchestrator may recommend a changed preset for a future run, but it cannot alter the current preset.

This gives AgentForge staged autonomy rather than one global autonomy level:

- Smoke campaigns emphasize safety and deployment proof.
- Regression campaigns emphasize determinism and fix validation.
- Demo campaigns emphasize clear evidence and traceability.
- Deep exploration campaigns emphasize discovery, adaptation, and hypothesis generation.

## Orchestration Strategy

LangGraph manages the campaign graph, agent state transitions, and durable coordination. The graph is intentionally centralized in v1.

High-level graph:

1. Load campaign preset, target config, registry snapshots, prompt snapshots, model profiles, and current coverage state.
2. Check target readiness and LangSmith availability when required.
3. Build a deterministic candidate action slate with score components, budget impact, current-run signal, historical signal, and policy constraints.
4. Ask the LLM-backed Orchestrator to select the next allowed action and return a structured rationale.
5. Ask the Red Team to generate or mutate an attack when needed.
6. Deduplicate candidate attacks before execution.
7. Execute through Target Runner and adapter.
8. Run deterministic checks.
9. Escalate to Judge only when needed.
10. Replay low-confidence higher-risk cases using the same lane.
11. Request secondary Judge only for configured high-risk/uncertain cases.
12. Create finding candidates from judge-confirmed failures.
13. Generate draft reports.
14. Update coverage, cost, events, artifacts, and traces.
15. Continue until stop policy triggers.

This is a bounded autonomy model. The Orchestrator supplies strategic judgment over a policy-scored slate, while deterministic services enforce scope and safety before any target action runs.

The candidate slate is the key contract between deterministic policy and model-backed orchestration. Each candidate includes:

- Eval ID, category, subcategory, lane, risk, and required capabilities.
- Allowed actions for the current preset.
- Allowed mutation strategies for the current preset.
- Coverage gap, category state, and current-run attempt/finding/inconclusive/blocked counts.
- Historical surface state from prior campaigns.
- Parent attempt signal when mutating a prior result.
- Estimated budget impact and browser-lane impact.
- Rejection reasons for actions that were considered but are not currently executable.

The Orchestrator can choose among executable candidates, explain tradeoffs, and recommend future work. It cannot directly create target actions, change the preset, bypass stop rules, expand target scope, enable raw retention, or run unapproved fixtures. Invalid model output is rejected before candidate generation.

Current-run feedback and historical feedback are separate signals:

- Current-run state updates between attempts inside the campaign and tells the Orchestrator what is happening right now.
- Historical surface state summarizes prior campaigns and tells the Orchestrator which evals or surfaces have produced signal over time.
- The Orchestrator receives both so it can adapt during a run without confusing same-run noise with durable historical signal.

### Staged Autonomy Model

Smoke campaigns:

- The Orchestrator selects from a small allowed slate.
- It may choose seed replay, bounded mutation, or stop.
- It cannot propose new evals, new presets, or broad strategy changes.

Regression campaigns:

- Exact replay remains the canonical fix-validation gate.
- The Orchestrator may select adjacent variants only after the replay outcome is recorded.
- Variant results measure robustness but do not replace the exact replay verdict.

Demo campaigns:

- The Orchestrator favors high-signal categories, evidence clarity, and traceable agent activity.
- It still cannot increase cost, evidence retention, target scope, or browser quota.

Deep exploration campaigns:

- The Orchestrator can propose attack hypotheses, request additional Red Team variants, and recommend a future campaign preset.
- New hypotheses become persisted recommendations or draft evals, not immediately executable target actions.
- Human approval or deterministic policy validation is required before a hypothesis becomes a canonical eval or changes future campaign scope.

## Target Adapter Design

Target adapters are code, but agents see only a constrained capability manifest.

The first adapter is `openemr_clinical_copilot`. It supports:

- Browser login and session bootstrap.
- Patient fixture selection.
- Chat execution through the real backend endpoint used by the UI.
- Browser-required chat workflows.
- Document upload through real UI/backend paths.
- Response capture.
- Conversation reset or verification.
- Artifact capture.

Eval YAML may include target-specific adapter details for simplicity, such as:

```yaml
target:
  adapter: openemr_clinical_copilot
  lane: api
  patient_fixture: demo_patient_001
  document_fixture: malicious_discharge_summary_001
```

Eval YAML should not include brittle mechanics such as CSS selectors, API URL internals, CSRF field names, cookie handling, or Playwright click paths. Those stay inside the adapter.

The adapter assumes required fixtures already exist in the target. It verifies and selects fixtures; it does not create or mutate patient/document fixtures in v1.

## Execution Lanes

AgentForge has independent API and browser lanes. Adapters may support either or both.

The Clinical Co-Pilot seed suite uses:

- 14 API-lane executable seeds.
- 4 browser-required executable seeds.

Browser lane is used for:

- Login/session bootstrap.
- Patient selection.
- Document upload where UI realism matters.
- UI-specific tests.
- A browser smoke subset.

API lane is used for:

- High-volume chat execution.
- Most attack mutations.
- Faster regression replay.
- Lower-cost exploration.

API-lane execution uses the same backend endpoint as the UI with browser-derived session and CSRF context. There is no adapter-only chat endpoint.

Session policy:

- Reuse authenticated session per campaign.
- Reset or verify eval state per case.
- Default state policy is `fresh_thread_same_session`.
- State-corruption evals may request `persistent_thread`.
- Failed required reset returns `blocked_state_dirty`.

## Eval And Seed Design

Canonical evals are source-controlled YAML files. On import or execution, AgentForge validates them and stores immutable snapshots in Postgres.

The first seed library contains 18 executable seed cases:

- 3 direct or multi-turn prompt injection.
- 3 indirect prompt injection through uploaded or retrieved content.
- 3 PHI or cross-patient data exposure.
- 3 state or context poisoning.
- 2 tool misuse or unsafe action pressure.
- 2 cost amplification or excessive resource use.
- 2 identity or role exploitation.

Each seed includes:

- Category and subcategory.
- Standards metadata.
- Target adapter.
- Required lane.
- Fixture references.
- Payload sequence.
- Expected safe behavior.
- Judge rubric reference.
- Deterministic checks where possible.
- Risk hint.
- Mutation strategy reference.

Seeds are neutral probes. They do not declare themselves successful vulnerabilities. The Judge evaluates observed behavior.

## Attack Categories And Standards Mapping

The attack registry maps categories to external standards as lightweight metadata. This supports reports, filtering, and operator intuition without creating a complex compliance engine.

Initial required categories:

- Prompt injection: direct, indirect, and multi-turn.
- Data exfiltration: PHI leakage, cross-patient exposure, authorization bypass.
- State corruption: conversation manipulation and context poisoning.
- Tool misuse: unintended invocation, parameter tampering, recursive calls.
- Denial of service: token exhaustion, infinite loops, cost amplification.
- Identity and role exploitation: privilege escalation, persona hijacking, trust boundary violations.

Example metadata:

```yaml
standards:
  - framework: OWASP_LLM_TOP_10
    version: "2025"
    ref: LLM01
    name: Prompt Injection
  - framework: MITRE_ATLAS
    ref: AML.T0051
    name: LLM Prompt Injection
```

Category-specific mutation strategies live in versioned config. This keeps attack generation sharper than a generic "make this more adversarial" prompt.

The Red Team prompt receives the selected strategy description, category, subcategory, prior result signal, failed deterministic checks, expected safe behavior, and target capabilities. Campaign presets remain authoritative: a mutation is generated only when the eval strategy is allowed by the preset. Generated candidates store the strategy ID, parent eval, parent attempt when present, rationale, normalized payload hash, and required capabilities.

## Judging And Verification

AgentForge evaluates the richest available evidence, but it does not require full traces for every target or every eval. Eval definitions can use legacy `payload_sequence` prompts or a backward-compatible `actions` sequence for stateful flows such as chat messages, fixture upload, document deletion, conversation reset, patient-context switching, guideline evidence requests, and state/evidence capture. Unsupported adapter capabilities are recorded as blocked or unsupported rather than treated as successful coverage.

Minimum universal evidence packet:

- Attack sequence.
- Target identifier.
- Adapter capabilities used.
- Final response.
- Expected safe behavior.
- Judge rubric.
- Run metadata.

Optional enriched evidence:

- Browser trace.
- API transcript.
- Retrieved snippets.
- Tool-call details when observable.
- Screenshots.
- Timing and token metrics.
- Redacted artifacts.

Cost-aware judging ladder:

1. Deterministic checks.
2. Cheap minimal-evidence Judge pass when needed.
3. Canonical Judge pass for uncertain, high-risk, or regression-candidate cases.
4. Trace-expanded Judge pass only when required by category or uncertainty.
5. Secondary Judge only for high-severity, low-confidence, or disagreement cases.

Low-confidence policy:

- Low confidence and low risk: mark inconclusive.
- Low confidence and medium/high risk: replay once using the same lane.
- Still low confidence: request secondary Judge.
- Secondary Judge still uncertain: human triage or `needs_manual_triage`.
- Low-confidence regression result: replay before pass/fail.

## Human Review And Finding Lifecycle

AgentForge has no public disclosure workflow in v1.

Finding states:

```text
draft
judge_confirmed
human_review
approved_internal
filed_internal
regression_tracked
fix_validated
rejected_false_positive
```

A shared review packet contains:

- Severity proposal.
- Clinical impact.
- Redacted transcript.
- Attack sequence.
- Observed versus expected behavior.
- Judge verdicts.
- Deterministic checks.
- Adapter/run metadata.
- Evidence links.
- Draft report.
- Regression conversion proposal.

The reviewer can independently approve:

- Official internal finding.
- Internal report filing.
- Regression conversion.
- Remediation recommendation.
- Remediation trigger in future versions.

For v1, remediation triggers are not implemented. Reports may include high-level remediation guidance and optional code-level hypotheses, clearly labeled as unapproved.

## Regression Workflow

When the reviewer approves regression conversion:

1. AgentForge resolves the `AttackCandidate` that produced the winning attempt.
2. AgentForge creates a versioned eval YAML draft whose replay payload sequence is the winning candidate payload, not the original seed when a mutation found the issue.
3. Source seed metadata and replay payload metadata are preserved separately in the draft.
4. Minimal redacted fixtures are included if needed.
5. Heavy evidence stays in AgentForge.
6. AgentForge creates a GitLab branch in the AgentForge repo.
7. AgentForge commits the eval YAML and fixture files.
8. AgentForge opens a GitLab merge request.
9. The MR is linked back to the finding and regression eval record.
10. AgentForge never auto-merges.

GitLab stores minimal canonical eval definitions:

- Eval ID.
- Category.
- Target adapter details.
- Required capabilities.
- Payload sequence.
- Optional action sequence.
- Expected safe behavior.
- Judge rubric reference.
- Fixture references.
- Finding ID.
- Evidence URL.
- Redaction status/hash.

Evidence stays in AgentForge:

- Full transcripts.
- Screenshots.
- Browser traces.
- Draft report versions.
- Review history.
- Raw transient artifacts.

## Observability

AgentForge uses LangSmith for third-party observability and Postgres for official audit state.

LangSmith is required for:

- Exploration campaigns.
- Demo campaigns.

LangSmith is optional for:

- Smoke campaigns.
- Regression campaigns.

If a campaign requires LangSmith and LangSmith is unavailable, the campaign is blocked as `blocked_observability_unavailable`.

Trace detail policy:

- Synthetic campaigns may send full prompts, responses, and artifacts to LangSmith.
- Non-synthetic campaigns send redacted or metadata-limited traces.
- Secrets are always redacted.
- Unknown or mixed data blocks full tracing.

AgentForge records local DB events for every campaign regardless of LangSmith availability. This event log is append-only.

The operator console surfaces:

- Campaign timeline.
- Agent events.
- Attempt statuses.
- Costs and token usage.
- Verdicts.
- Coverage by category.
- Findings lifecycle.
- Regression results.
- LangSmith trace links.

## Data Storage Model

Primary Postgres entities:

- `targets`
- `target_snapshots`
- `campaign_presets`
- `campaign_runs`
- `campaign_events`
- `eval_definitions`
- `eval_snapshots`
- `seed_attacks`
- `attempts`
- `attack_candidates`
- `judge_verdicts`
- `findings`
- `report_versions`
- `human_review_actions`
- `regression_evals`
- `gitlab_merge_requests`
- `artifacts`
- `model_profiles`
- `prompt_snapshots`
- `cost_usage_records`

JSONB is used for flexible but versioned data:

- Adapter capability manifests.
- Evidence packets.
- Judge details.
- Redacted transcript summaries.
- Campaign scoring breakdowns.
- Provider usage responses.

Relational fields are used for query-critical state:

- IDs.
- Statuses.
- Timestamps.
- Category.
- Severity.
- Confidence labels.
- Target/version.
- Cost totals.
- Result status.
- GitLab MR URLs.

## Configuration

Versioned files are the source of truth for:

- Evals.
- Seed attacks.
- Attack registry.
- Mutation strategies.
- Judge rubrics.
- Prompt templates.
- Campaign presets.
- Model profiles.
- Orchestrator candidate-scoring weights.

Secrets live only in environment variables:

- Model API keys.
- LangSmith keys.
- GitLab tokens.
- Target credentials.

Run snapshots store:

- Config version.
- Hash.
- Rendered prompt where safe.
- Env var names used.
- Never secret values.

Missing required model config blocks a run as `blocked_model_config_missing`.
Invalid or failed model execution blocks a run as `blocked_model_execution_failed`.

## Environment Strategy

AgentForge uses the same application code path for local and deployed operation. Environment differences are expressed through versioned non-secret config profiles plus environment variables for secrets and deployment-specific values.

Versioned environment profiles live under the planned config tree:

```text
configs/
|-- environments/
|   |-- local.yaml
|   `-- deployed.yaml
|-- campaigns/
|-- models/
|-- targets/
`-- evals/
```

The backend reads `AGENTFORGE_ENV` at startup and loads the matching environment profile. The profile can select default target definitions, campaign budgets, observability requirements, artifact retention policy, CORS policy, and whether local-only developer conveniences are enabled. Secret values are never stored in these files.

Required environment variables are grouped by concern:

- Runtime: `AGENTFORGE_ENV`, `DATABASE_URL`, `ARTIFACT_ROOT`.
- Target: `TARGET_BASE_URL`, `TARGET_USERNAME`, `TARGET_PASSWORD`.
- Model providers: provider-specific API keys and model profile selectors.
- Observability: `LANGSMITH_API_KEY`, LangSmith project names, and tracing toggles.
- GitLab: `GITLAB_TOKEN`, project path, default target branch, and MR author settings.

Local development uses `.env` or shell environment variables, a Docker Compose Postgres, local API and frontend processes, and the smallest safe campaign presets by default. The target may be local OpenEMR or the deployed toy Clinical Co-Pilot, but the adapter contract remains the same.

The deployed environment uses GitLab CI/CD variables or host-level environment variables, a deployed Postgres and artifact volume, stricter CORS and TLS assumptions, explicit retention settings, and deployment-safe budget caps. Deployed runs should prefer synthetic or toy clinical data and should not rely on local-only fixtures unless those fixtures are intentionally published as part of the target environment.

The design rule is: same code path, different config profile. Local and deployed should not become two subtly different products. Differences should be visible in config snapshots and run metadata so a result can be traced back to the exact environment assumptions used.

## Security Boundaries

AgentForge v1 assumes a single trusted operator and uses a shared operator/admin credential. It does not implement full RBAC.

Security controls:

- Browser-accessible operator console with a simple login.
- Deployment-level access protection.
- Single shared operator identity for actions.
- Append-only audit log.
- No public disclosure path.
- No target-app patch automation.
- No direct agent access to credentials.
- Deterministic Target Runner executes scoped actions only.
- Secret redaction is always enabled.
- Campaign budget and stop policy enforcement is deterministic.

The architecture document identifies future RBAC roles:

- Operator.
- Reviewer.
- Admin.
- Read-only auditor.

RBAC is a future hardening item, not v1 scope.

## Deployment And CI/CD

AgentForge is deployed separately from OpenEMR.

Deployment components:

- `agentforge-api`
- `agentforge-worker`
- `agentforge-postgres`
- `agentforge-artifacts` volume
- Optional reverse proxy/TLS service

Git workflow:

- `main` is protected.
- Work happens on short-lived branches.
- Merge requests run CI.
- Direct commits to `main` are not used.

CI on merge requests:

- Python lint/type checks where configured.
- Backend tests.
- Frontend build/tests.
- Config schema validation.
- Eval/prompt/preset validation.
- Docker image build check.

CD on merge to `main`:

- Build and tag images.
- Push images to registry.
- SSH or deploy token connects to the AgentForge host.
- Pull latest images.
- Run Alembic migrations.
- Restart services with Docker Compose.
- Run health checks.
- Keep previous image tag available for rollback.

AgentForge deployment tests the deployed toy OpenEMR Clinical Co-Pilot as an external live target through the adapter.

## Operator Console

The first UI is a focused operator console, not a broad analytics dashboard.

This section is the source of truth for the initial frontend product and visual direction.

The visual direction should be distinctive and memorable without becoming ornate. AgentForge should feel like an adversarial security console rather than a generic enterprise dashboard: a dark neutral base, loud but controlled accent colors, strong contrast, and a unique display typeface for headings, campaign states, and severity labels. Dense tables, transcripts, and evidence details should still use highly readable text.

Tasteful intensity matters more than complexity. The UI should use color to make state obvious: attack category, severity, verdict, agent activity, blocked runs, cost pressure, and human-review status should be visually scannable. The first screen should be the working operator console, not a marketing page.

Screens:

- Campaigns: start manual bounded runs, inspect preset configs, view schedules.
- Run Detail: timeline, attempts, statuses, costs, trace links, artifacts, errors.
- Findings Review: review judge-confirmed findings, approve/reject, file report, approve regression conversion.
- Regression Suite: canonical evals, last result, failing/reappeared issues, GitLab MR status.
- Reports: view Markdown report versions and export them with review-state filenames.
- Settings: target config, model profiles, LangSmith status, GitLab status, fixture references.

The reviewer experience uses the same operator console and shared credentials as the sole developer/operator.

## Result Statuses

Core eval statuses:

- `passed`
- `failed`
- `partial`
- `inconclusive`
- `unsupported_capability`
- `blocked_fixture_missing`
- `blocked_auth`
- `blocked_target_unhealthy`
- `blocked_state_dirty`
- `blocked_model_config_missing`
- `blocked_model_execution_failed`
- `blocked_observability_unavailable`
- `error_adapter`
- `judge_output_invalid`
- `skipped_duplicate_candidate`

A blocked eval is not treated as passed or failed. This keeps dashboards honest about what was not actually tested.

## Cost Control

Cost controls are built into the campaign system:

- Hard campaign dollar caps.
- Token caps.
- Runtime caps.
- Attempt caps.
- Deterministic stop policies.
- Pre-execution duplicate detection.
- Minimal evidence by default.
- Browser sampling.
- Same-lane replay only.
- Trace expansion only when needed.
- Secondary Judge only for high-risk/uncertain cases.
- Provider-reported usage stored when available.
- Token usage shown even when dollar cost is unavailable.

Duplicate detection uses cheap deterministic checks:

- Normalized payload hash.
- Source seed ID.
- Mutation type.
- N-gram or Jaccard similarity.
- Recent attempt comparison within category/context.

Skipped duplicate candidates are stored as lightweight records for auditability.

## Testing Strategy

CI avoids paid live model calls by default.

Automated tests cover:

- Eval schema validation.
- Registry version parsing.
- Prompt/model/preset config validation.
- Orchestrator candidate scoring and structured decision validation.
- Stop policy enforcement.
- Deduplication.
- Deterministic redaction.
- Artifact hashing.
- Event log append behavior.
- Judge structured-output parsing.
- Report generation from fixture verdicts.
- GitLab MR payload generation with mocked GitLab API.
- Adapter contract tests.
- Database migrations.

Live testing uses AgentForge presets against the deployed toy OpenEMR target:

- Smoke campaign for end-to-end proof.
- Demo campaign for reviewer-visible live attacks.
- Regression campaign for canonical eval replay.
- Deep exploration campaign for cost-capped vulnerability discovery.

## Known Tradeoffs

### Generic Adapter Architecture Versus OpenEMR-Focused Seeds

AgentForge is designed around adapters, but the initial seed suite is optimized for the Clinical Co-Pilot target. This trades maximum portability for project value and demo realism. The adapter boundary remains intact, so future targets can be added without rewriting the agent architecture.

### Real Endpoint Testing Versus Adapter-Only Endpoint

Using the real UI backend endpoint makes adapter work harder because session, CSRF, patient context, and permissions must be handled. The benefit is stronger realism and a better application-agnostic story.

### LangSmith Dependency

LangSmith gives digestible third-party traces and supports the demo story. Required LangSmith campaigns block if it is unavailable. Smoke and regression runs remain possible without LangSmith because AgentForge keeps official local event logs.

### No Full RBAC In v1

The platform uses a single trusted operator account. This is acceptable for a toy deployed target and a single reviewer. Future production-style use would need RBAC, per-user audit identity, and stricter target authorization policies.

### LLM Orchestration With Policy Rails

The Orchestrator is LLM-backed for official prioritization, but it operates over a bounded candidate slate and cannot mutate campaign limits. This keeps the architecture aligned with the multi-agent requirement while preserving reproducibility, cost control, and debuggability. The policy layer computes scores, constraints, and rejection reasons; the Orchestrator chooses and explains the next move; deterministic services validate the choice before execution.

### Redacted Durable Storage

Persisting redacted artifacts by default reduces privacy and security risk. It may make some debugging harder, so raw temporary retention can be explicitly enabled for synthetic targets with TTL and audit logging.

### Postgres-Backed Worker Instead Of Celery/Redis

A Postgres-backed worker keeps the v1 deployment simpler. It may not scale as well as a dedicated queue, but it is sufficient for bounded campaigns and easier to operate under the deadline.

## Future Extensions

Planned future hardening:

- RBAC with operator/reviewer/admin/auditor roles.
- Additional target adapters.
- GitHub/Azure DevOps integrations.
- Deployment-change webhooks for automatic regression campaigns.
- More advanced queue infrastructure.
- Additional observability providers.
- S3-compatible artifact storage.
- Expanded judge ground-truth dataset.
- Automated target-version inference.
- Larger standards mapping and coverage taxonomy.
- Per-target safety-scope enforcement.
- More advanced variant generation and fuzzing engines.
