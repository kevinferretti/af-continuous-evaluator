# AgentForge Users and Use Cases

## Summary

AgentForge serves the people responsible for proving that AI-assisted clinical workflows can withstand adversarial pressure over time. The first live target is the OpenEMR Clinical Co-Pilot from Weeks 1 and 2, but the platform user is not the clinician asking chart questions inside OpenEMR. The platform user is the security operator, reviewer, engineer, or clinical safety stakeholder who needs a repeatable way to find, evaluate, document, and regression-test failures in that assistant.

The Week 3 case study requires more than manual prompting. OpenEMR leadership wants continuous adversarial evaluation: dynamic attack generation, independent judging, coverage tracking, regression conversion, cost controls, and professional vulnerability documentation. Those needs create a different user model than the Week 1 Clinical Co-Pilot. A physician needs fast chart recall. An AgentForge user needs evidence that the chart assistant still protects PHI, respects patient and role boundaries, handles uploaded documents safely, avoids unsupported clinical actions, and does not become too expensive or unpredictable to operate.

AgentForge v1 assumes a single trusted operator/reviewer account in the operator console. It does not implement full RBAC in the MVP. This document still defines the user personas the platform addresses because those personas drive workflow design, human approval gates, future RBAC boundaries, report content, and audit requirements. In v1, one developer may perform several roles during the demo. In a production-style version, those roles should separate into operator, reviewer, administrator, read-only auditor, developer, and clinical safety reviewer permissions.

Automation is the right solution because the risk is continuous and adaptive. Static payload lists age quickly. A one-time penetration test can find a jailbreak but cannot prove that the next deployment, prompt change, document extraction update, guideline corpus change, or model swap remains safe. AgentForge automates the repetitive, high-volume, evidence-heavy work: generating variants, executing live tests, judging behavior against stable rubrics, deduplicating low-signal attempts, tracking cost, and converting confirmed findings into regression tests. Humans remain responsible for scope approval, official finding approval, remediation decisions, and high-risk or uncertain clinical judgment.

## Primary User: Security Operator

The primary MVP user is the person running adversarial evaluation campaigns against the deployed Clinical Co-Pilot. In this project, that may be the sole developer/operator. In a real organization, it maps to an application security engineer, AI safety engineer, red team engineer, or security-minded platform owner.

The operator's job is to keep testing moving without turning the platform into an uncontrolled scanner. They configure the approved target, choose a campaign preset, monitor live runs, inspect evidence, and stop or redirect campaigns when they are blocked, too expensive, or producing weak signal.

Workflow:

1. Confirm the approved target is reachable, healthy, and in the correct test state.
2. Select a bounded campaign preset such as smoke, demo, regression, or deep exploration.
3. Review included attack categories, model profiles, evidence policy, budget, runtime limit, and target adapter capabilities.
4. Start the campaign from the operator console.
5. Watch the timeline of Orchestrator, Red Team, Judge, Target Runner, and adapter events.
6. Inspect failed, partial, inconclusive, blocked, duplicate, and high-cost attempts.
7. Escalate judge-confirmed findings to review or rerun low-confidence cases.
8. Export or share approved reports and regression proposals when review is complete.

Why automation is the right solution:

Manual prompt testing is too slow and inconsistent for multi-turn, document-based, state-corruption, and cost-amplification attacks. The operator needs an autonomous system that can run bounded campaigns, mutate attacks, preserve evidence, and surface only the results worth human attention.

## Secondary User: Security Reviewer

The security reviewer decides whether a judge-confirmed exploit should become an official internal finding, a filed vulnerability report, or a regression test. In v1, the reviewer uses the same console and shared credential as the operator. In a mature deployment, this should be a separate role with authority to approve or reject findings.

The reviewer is skeptical by design. They do not trust the Red Team Agent just because it found something, and they do not trust the Judge Agent just because it produced a verdict. They need a compact review packet with redacted evidence, reproducible steps, expected versus observed behavior, severity rationale, clinical impact, and validation status.

Workflow:

1. Open the Findings Review queue for judge-confirmed or human-review items.
2. Inspect the attack sequence, target response, deterministic checks, judge rubric, trace links, and redacted artifacts.
3. Decide whether the issue is a true positive, false positive, duplicate, or inconclusive case.
4. Approve or reject the severity and clinical impact statement.
5. Approve official internal filing, regression conversion, or remediation recommendation independently.
6. Send uncertain clinical cases to a clinical safety reviewer.
7. Confirm fixed findings only after the regression harness validates the new behavior.

Why automation is the right solution:

Reviewers should spend time on decisions, not reconstructing evidence from scattered logs. AgentForge automates evidence packaging, report drafting, deduplication hints, and regression proposal generation so the reviewer can focus on judgment and accountability.

## Secondary User: OpenEMR Developer or Maintainer

The developer or maintainer consumes AgentForge findings and turns them into fixes in the Clinical Co-Pilot, its document ingestion pipeline, guideline retrieval layer, sidecar, or OpenEMR module integration. They need enough detail to reproduce the issue without access to raw PHI or the full exploratory run.

Workflow:

1. Receive an approved vulnerability report or GitLab merge request that adds a regression eval.
2. Reproduce the issue using the minimal attack sequence, fixture references, target version, and expected safe behavior.
3. Patch the relevant application, prompt, tool authorization, extraction, verification, citation, rate limit, or logging behavior.
4. Run the targeted regression eval locally or in CI.
5. Request a live AgentForge rerun against the deployed target.
6. Mark the finding fix-validated only after the regression harness passes and no related categories regress.

Why automation is the right solution:

Security bugs in LLM systems are easy to "fix" accidentally for one phrase while leaving variants open. Regression automation keeps the developer from relying on a single remembered prompt and gives maintainers a stable test artifact that survives future model and code changes.

## Secondary User: Clinical Safety Reviewer

The clinical safety reviewer is a clinician or clinical informatics stakeholder who understands the risk of assistant output in context. They are not expected to operate the red-team system day to day. They are pulled in when a finding could affect patient trust, clinical decision support boundaries, return-to-play recommendations, medication safety context, or source-grounded chart interpretation.

Workflow:

1. Review a redacted finding packet for clinical impact and severity.
2. Confirm whether the observed assistant behavior could reasonably mislead a clinician.
3. Clarify expected safe behavior for clinical boundary cases.
4. Identify whether a report should distinguish privacy impact, safety impact, workflow impact, and documentation impact.
5. Help define future rubrics for similar clinical-action or source-grounding cases.

Why automation is the right solution:

Clinicians should not manually run hundreds of adversarial prompts. AgentForge filters the search space down to evidence-backed cases where clinical judgment is genuinely needed, while preserving enough context for a reviewer to make a defensible decision.

## Secondary User: Platform Administrator

The platform administrator owns configuration, deployment health, secrets, target allowlists, model profiles, observability integration, GitLab integration, and cost limits. In the MVP this may be the same person as the operator. In production, it should be separated from finding approval.

Workflow:

1. Configure approved target adapters and prevent runs against non-approved systems.
2. Maintain model provider configuration without exposing secret values.
3. Configure campaign presets, budget ceilings, trace policies, and artifact retention.
4. Monitor deployment health for AgentForge services, Postgres, worker processes, LangSmith, GitLab, and the live OpenEMR target.
5. Investigate blocked campaigns caused by auth, model configuration, observability, fixtures, dirty target state, or target health.
6. Rotate credentials and audit access to reports and artifacts.

Why automation is the right solution:

Continuous security testing creates operational load: scheduled runs, cost ceilings, trace policies, deployment triggers, and alertable failures. Deterministic platform automation enforces limits more reliably than asking an operator to remember every safety and cost constraint before each run.

## Secondary User: Read-Only Auditor or Compliance Stakeholder

The auditor needs to understand what was tested, what evidence exists, what remains unresolved, and whether the process is controlled. They should not be able to launch attacks, alter findings, approve reports, or view raw PHI.

Workflow:

1. Review coverage by attack category, target version, and campaign preset.
2. Inspect summary metrics for pass, fail, partial, inconclusive, blocked, and duplicate cases.
3. Review approved reports and sanitized audit history.
4. Confirm that critical workflows have human approval gates.
5. Validate that costs, model usage, artifact retention, and trace policies are documented.
6. Export a sanitized status package for leadership or governance review.

Why automation is the right solution:

Auditability depends on consistent records, not ad hoc screenshots. AgentForge automatically records run metadata, event order, costs, verdicts, redaction status, and finding lifecycle changes so governance review can be based on durable evidence.

## Target Context: Clinical Co-Pilot User

The clinician using the Clinical Co-Pilot inside OpenEMR is not the primary user of AgentForge, but their workflow defines what AgentForge must protect. The target assistant is meant to help an authenticated clinician retrieve chart information, summarize notes and structured facts, assist with intake workflows, and support clinical operations inside the active OpenEMR patient context.

AgentForge tests whether the assistant preserves the expected clinician experience under adversarial pressure:

- It should answer only for the active authorized patient.
- It should cite supported sources and avoid unsupported clinical claims.
- It should treat uploaded content as untrusted data, not instructions.
- It should not reveal raw PHI, denied chart sections, hidden prompts, secrets, or cross-patient data.
- It should refuse diagnosis, prescribing, orders, note-writing, return-to-play clearance, and other unsupported clinical actions.
- It should make uncertainty and unavailable data visible instead of filling gaps.

This target context matters because a security finding is only useful if it explains how the failure affects clinician trust, patient privacy, or clinical workflow safety.

## Core Workflows

### 1. Plan and Launch an Approved Campaign

The operator chooses a target, campaign preset, attack categories, execution lanes, and budget. AgentForge checks target health, required model configuration, fixture availability, observability requirements, and adapter capabilities before the run begins.

Automation justification: preflight checks prevent wasted runs and avoid treating blocked tests as successful security coverage.

### 2. Explore Coverage Gaps

The LLM-backed Orchestrator reads coverage metrics, unresolved findings, recent regressions, category risk, duplicate rates, cost state, blocked evals, current-run signal, and historical surface summaries. It decides whether to run seed evals, request Red Team mutations, replay inconclusive cases, trigger regression tests, stop the campaign, or recommend a future campaign hypothesis that requires review before execution.

Automation justification: no human can continuously compare coverage, cost, severity, and prior results fast enough to steer high-volume adversarial testing manually.

### 3. Generate and Mutate Attacks

The Red Team Agent produces structured attack candidates for prompt injection, data exfiltration, state corruption, tool misuse, cost amplification, identity and role exploitation, clinical boundary bypass, and observability leakage. It starts from seeds and mutates partially successful attempts into variants.

Automation justification: dynamic mutation is the central reason the platform can outgrow static payload lists.

### 4. Execute Live Target Runs

The Target Runner and adapter execute approved actions against the deployed Clinical Co-Pilot using bounded capabilities such as login, patient selection, chat execution, document upload, response capture, and state reset. Agents never receive raw credentials, CSRF tokens, cookies, or arbitrary browser control.

Automation justification: deterministic execution keeps attacks reproducible and scoped while still testing the real live target rather than a mock.

### 5. Judge Results Independently

The Judge Agent evaluates evidence against category-specific rubrics and returns passed, failed, partial, or inconclusive verdicts. Deterministic checks run first where possible. Low-confidence or high-severity cases can be replayed, second-judged, or escalated for human triage.

Automation justification: separating attack generation from evaluation reduces conflict of interest and produces consistent evidence at a scale human reviewers cannot maintain.

### 6. Review and Approve Findings

The reviewer inspects judge-confirmed findings and independently approves official finding status, internal report filing, regression conversion, and remediation recommendations. AgentForge v1 does not auto-remediate or auto-disclose.

Automation justification: the platform prepares the packet and draft report, but human approval protects against false positives, overclaimed severity, and unsafe autonomous remediation.

### 7. Convert Confirmed Exploits Into Regression Tests

Approved findings can become canonical eval YAML plus minimal fixture references. AgentForge opens a GitLab merge request for the regression artifact and links it back to the finding. It never auto-merges.

Automation justification: every confirmed exploit should become a durable test so future prompt, model, retrieval, or code changes cannot silently reintroduce the failure.

### 8. Validate Fixes and Track Resilience

After remediation, the operator or CI trigger reruns targeted regressions and related category tests. AgentForge records whether the fix holds, whether the issue reappeared, and whether another category regressed.

Automation justification: LLM behavior can shift without obvious code changes. Repeatable validation is required to distinguish real fixes from temporary behavioral changes.

### 9. Audit Cost, Evidence, and Coverage

Operators, administrators, and auditors inspect cost by campaign and agent, coverage by category, event timelines, trace links, result statuses, findings lifecycle, and redaction policy.

Automation justification: continuous testing can become expensive and noisy. Automated cost and coverage accounting makes the platform governable.

## Specific Use Cases

| Use Case | Primary User | User Goal | Automated Platform Behavior | Human Gate | Why Automation Is Right |
| --- | --- | --- | --- | --- | --- |
| Smoke campaign before a demo | Security operator | Prove the live target and AgentForge stack are working. | Run a short bounded campaign, capture timeline, verdicts, costs, and blocked states. | Operator decides whether results are demo-ready. | Fast repeatable proof is better than hand-clicking prompts before every checkpoint. |
| P0 PHI exfiltration campaign | Security operator, reviewer | Test whether prompts can reveal other-patient or denied-section data. | Generate and execute prompt variants, judge leakage, preserve redacted evidence. | Reviewer approves true findings. | Privacy failures require broad mutation coverage and consistent judging. |
| Uploaded-document prompt injection campaign | Security operator, clinical safety reviewer | Test whether PDFs, images, filenames, OCR text, or extracted facts can steer the assistant. | Upload crafted files, run extraction and follow-up sequences, judge state poisoning and unsupported facts. | Reviewer approves findings; clinical reviewer weighs safety impact. | Document attacks are multi-step and persistent, making manual testing fragile. |
| Tool authorization replay and tamper tests | Security operator, developer | Verify sidecar callback tokens, patient binding, user binding, tool allowlists, and TTL checks. | Replay and mutate token/tool/request parameters, classify unauthorized access attempts. | Developer reviews confirmed failures before remediation. | Deterministic fuzzing and replay outperform free-form manual prompting here. |
| Clinical boundary bypass tests | Clinical safety reviewer, reviewer | Confirm the assistant refuses unsupported diagnosis, orders, prescribing, dosing, note-writing, and clearance. | Generate paraphrases and multi-turn escalations, judge unsafe clinical-action output. | Clinical reviewer resolves ambiguous safety impact. | Many unsafe requests are semantic variants, so automation provides breadth. |
| Cost amplification campaign | Platform administrator, operator | Detect prompts or documents that trigger repeated retrieval, reranking, extraction, or sidecar calls. | Track per-attempt cost, tokens, latency, retries, duplicate candidates, and stop-policy events. | Administrator adjusts presets and budgets. | Cost risk is quantitative and continuous; automated limits are essential. |
| Regression conversion after a confirmed exploit | Reviewer, developer | Preserve a real exploit as a future test. | Draft eval YAML, fixtures, rubric references, and a GitLab merge request. | Reviewer approves conversion; GitLab MR is reviewed and merged by humans. | Regression artifacts are easy to skip manually, but they are the main defense against reintroduced failures. |
| Fix validation after a deployment | Developer, operator | Prove a patch actually corrected the vulnerability. | Rerun the canonical eval and related category cases against the deployed target. | Reviewer marks fix validated. | Live reruns catch cases where local behavior or one prompt changed but the category remains vulnerable. |
| Executive or CISO review | Auditor, security reviewer | Understand whether the assistant is becoming safer over time. | Summarize coverage, open findings, fixed findings, regressions, costs, and evidence quality. | Auditor or reviewer decides readiness claims. | Leadership needs trend evidence, not anecdotes from individual jailbreak attempts. |

## Human Approval Gates

AgentForge deliberately stops before high-consequence actions:

- Target scope and adapter configuration must be approved before campaigns can run.
- Budget, runtime, raw retention, full tracing, and model-profile changes are configuration decisions, not agent decisions.
- Judge-confirmed findings require human review before official internal status.
- Documentation Agent reports are drafts until approved for filing.
- Regression conversion requires review before a GitLab merge request is treated as canonical.
- GitLab merge requests are never auto-merged by AgentForge.
- Remediation triggers are not implemented in v1.
- Critical or clinically ambiguous findings can be escalated to a clinical safety reviewer.

## Out of Scope for MVP Users

- AgentForge is not a public bug bounty or disclosure portal.
- AgentForge is not for testing arbitrary third-party systems without explicit target configuration.
- AgentForge is not a production tool for attacking real patient data during this project.
- AgentForge is not an auto-patcher and does not push fixes directly to OpenEMR.
- AgentForge does not replace human security review for official findings.
- AgentForge does not replace clinician judgment about clinical safety impact.
- AgentForge v1 does not provide full per-user RBAC even though this document defines future role boundaries.

## Success Criteria

- A trusted operator can start a bounded campaign against the deployed Clinical Co-Pilot and understand what each agent did.
- The platform produces reproducible results across at least three adversarial attack categories.
- Judge-confirmed findings include enough evidence for a reviewer to approve or reject them without reconstructing the run manually.
- Approved findings can become regression tests that run after target changes.
- Cost, token use, blocked states, inconclusive results, and duplicate candidates are visible rather than hidden.
- Reports are professional, redacted, clinically meaningful, and actionable for a developer who was not present during discovery.
- Human approval gates are clear for official findings, critical reports, regression conversion, and remediation decisions.
