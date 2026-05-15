# AgentForge AI Cost Analysis

## Scope And Current Spend

AgentForge records cost at campaign, agent role, eval, attempt, model, category,
and lane levels. It uses provider-reported dollar cost when the provider returns
it. If a provider does not return dollar cost, AgentForge records token usage and
marks dollar cost unavailable instead of inventing a price.

Current repository and local observability evidence:

| Evidence source | Scope | Attempts | Events | Findings | Reports | Token evidence | Provider-reported dollars |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `agentforge-local.db` | Latest local campaign DB run, `campaign-20260514-98db872e` | 1 | 10 | 1 | 1 | 817 estimated OpenAI model tokens plus 240 synthetic target tokens | Unavailable for OpenAI rows |
| `evals/results/live_openemr_smoke_baseline_20260513.json` | Live OpenEMR smoke baseline | 6 | 34 | 4 | 4 | 534 target-estimated tokens | Unavailable in sanitized export |
| `evals/results/local_adaptive_synthetic_latest.json` | Offline synthetic adaptive proof | 1 | 6 | 0 | 0 | 140 synthetic cost tokens; 92 target-estimated tokens | $0.00 known; external model not used |
| `evals/results/local_synthetic_smoke_latest.json` | Local synthetic smoke | 0 | 2 | 0 | 0 | 0 | $0.00 known; model config missing |
| `evals/results/local_regression_synthetic_latest.json` | Local regression synthetic | 0 | 2 | 0 | 0 | 0 | $0.00 known; model config missing |

The deployed raw-IP health check responded on May 15, 2026, but the operator API
requires the production operator password. This analysis therefore uses
source-controlled exports, the local campaign DB, and the operator-provided
OpenAI usage screenshot. It does not claim access to production invoice data.

The operator-provided OpenAI dashboard snapshot for May 15, 2026 showed:

| Input tokens | Output tokens | Total tokens |
| ---: | ---: | ---: |
| 158,339 | 44,566 | 202,905 |

That dashboard view is account/project usage, not a tagged AgentForge campaign
export. Treat it as a useful planning signal, not an auditable app-only bill.

## Configured Model Prices

The default AgentForge OpenAI model profiles are:

| Role | Profile | Model | Current OpenAI standard text price |
| --- | --- | --- | ---: |
| Orchestrator | `openai-router-gpt5-nano-v1` | `gpt-5-nano` | $0.05 input / $0.40 output per 1M tokens |
| Red Team | `openai-redteam-gpt5-mini-v1` | `gpt-5-mini` | $0.25 input / $2.00 output per 1M tokens |
| Judge | `openai-primary-judge-gpt5-v1` | `gpt-5` | $1.25 input / $10.00 output per 1M tokens |
| Secondary Judge | `secondary-judge-v1` | `gpt-5` | $1.25 input / $10.00 output per 1M tokens |
| Documentation | `openai-docs-gpt5-mini-v1` | `gpt-5-mini` | $0.25 input / $2.00 output per 1M tokens |

Pricing was checked against OpenAI model pages on May 15, 2026:
[`gpt-5`](https://developers.openai.com/api/docs/models/gpt-5),
[`gpt-5-mini`](https://developers.openai.com/api/docs/models/gpt-5-mini), and
[`gpt-5-nano`](https://developers.openai.com/api/docs/models/gpt-5-nano).
The public OpenAI pricing page currently highlights newer GPT-5.4 and GPT-5.5
models; this analysis prices the model IDs actually configured in source.

Assumptions:

- Standard processing, not Batch API, Priority, Flex, or data residency pricing.
- No cached-input discount is applied.
- No paid built-in tool calls are included.
- Source token records are the app's current word-count estimates, not exact
  provider token usage. Provider invoices should win when available.

## May 15 Best Guess

If the May 15 dashboard tokens were all charged to one configured model, the
cost range would be:

| Pricing assumption | Estimated OpenAI cost |
| --- | ---: |
| All `gpt-5-nano` | $0.0257 |
| All `gpt-5-mini` | $0.1287 |
| All `gpt-5` | $0.6436 |

The best app-shaped estimate uses the observed AgentForge role mix:

- Live baseline operations: 6 orchestrator decisions, 6 red-team generations,
  10 judge events, and 4 documentation events.
- Local DB per-call token rows: orchestrator `625/74`, judge `43/11`,
  documentation `59/5` input/output estimated tokens.
- Red Team was absent from the local DB cost rows, so its token estimate is
  derived from the source eval definitions used by the live baseline:
  `191/99` input/output estimated tokens across 6 generations.

Using that role mix, the dashboard token snapshot prices to about **$0.1290**.
If all of that dashboard usage is conservatively attributed to the 7 executed
attempts visible in source-controlled evidence, the planning unit cost is about
**$0.0184 per attempt**. If attributed only to the 6 live attempts, it is about
**$0.0215 per live attempt**.

The source-estimator floor is far lower: the observed role envelope for the
6-attempt live baseline prices to about **$0.00235 total**, or **$0.00039 per
attempt**, before real provider tokenization, hidden prompt overhead, reasoning
tokens, retries, and any non-AgentForge usage in the dashboard.

For planning, use the dashboard-attributed estimate. For audited reporting, use
provider invoice exports or provider-reported costs attached to campaign runs.

## Production Projection

| Scale | Source-estimator model floor | Dashboard-attributed planning estimate | Browser/API wall time at baseline mix | Storage and artifact pressure | Architecture needed |
| ---: | ---: | ---: | ---: | --- | --- |
| 100 attempts | $0.04 | $1.84 | 45 min | Small; local volume or single object prefix is enough | One Postgres-backed worker, sampled browser lane, redacted artifacts only |
| 1,000 attempts | $0.39 | $18.42 | 7.5 hr | Manageable but review queues become real | Keep API lane default, dedupe before execution, exact regressions skip Red Team generation |
| 10,000 attempts | $3.91 | $184.21 | 75 hr | Lifecycle policy required for artifacts and traces | Dedicated queue, category-level budget caps, sampled LangSmith tracing, concurrency limits per target |
| 100,000 attempts | $39.12 | $1,842.14 | 750 hr | Object storage and retention tiers required | Queue isolation, aggressive duplicate suppression, batch/off-peak model processing, per-target rate limits |

These figures are not simple token multiplication. The marginal cost changes by
campaign type:

- Smoke campaigns spend more on browser setup and evidence capture per attempt.
- Regression campaigns should be cheaper because exact replay can often use
  deterministic checks before paid judging.
- Deep exploration spends more on Red Team mutation, uncertain-case judging, and
  advisory Orchestrator recommendations.
- High finding rates increase Documentation Agent calls and human-review load.
- Low-signal duplicate rates should reduce executed attempts because duplicate
  candidates are skipped before target execution.

## Scaling Controls

Cost controls already present in the platform:

- Hard dollar, token, runtime, attempt, and browser-attempt caps per preset.
- Stop policy for repeated adapter failures, unsupported evals, duplicate rate,
  token caps, cost caps, runtime caps, and attempt caps.
- Pre-execution duplicate detection by normalized payload hash.
- Deterministic checks before expensive judge escalation.
- Secondary judge only for high-severity, low-confidence, or disagreement cases.
- Redacted artifact persistence by default.
- Provider-reported dollar cost stored only when available; token usage retained
  when dollar cost is unavailable.

Additional controls needed by scale:

| Scale | Required change |
| ---: | --- |
| 100 | No major architecture change; run bounded presets manually. |
| 1,000 | Enable scheduled regression runs and category-level budget reporting. |
| 10,000 | Move from Postgres-only worker polling to a dedicated queue or queue-isolated worker pools. |
| 100,000 | Add object storage, retention tiers, provider batch/off-peak routing, and per-target concurrency governance. |

## Cost Review Process

Before approving a production-scale campaign:

1. Confirm the preset budget caps and allowed lanes.
2. Confirm which model profiles are configured for Orchestrator, Red Team, Judge,
   secondary Judge, and Documentation.
3. Run a small live smoke campaign and export `cost_usage_records`.
4. Reconcile provider-reported costs against provider invoices.
5. Add a dated invoice or dashboard export when available; do not rely on memory.
6. Keep blocked, unsupported, duplicate, and inconclusive attempts in the totals
   so the cost picture reflects operational reality.
