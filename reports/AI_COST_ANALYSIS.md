# AgentForge AI Cost Analysis

## Scope And Current Spend

AgentForge records cost at campaign, agent role, eval, attempt, model, category,
and lane levels. It uses provider-reported dollar cost when the provider returns
it. If a provider does not return dollar cost, AgentForge records token usage and
marks dollar cost unavailable instead of inventing a price.

Current repository evidence:

| Evidence source | Scope | Attempts | Target-estimated tokens | Browser/API wall time | Provider-reported dollars |
| --- | --- | ---: | ---: | ---: | ---: |
| `evals/results/live_openemr_smoke_baseline_20260513.json` | Live OpenEMR smoke baseline | 6 | 534 | 162.09 sec | Unavailable |
| `evals/results/live_openemr_smoke_latest.json` | Latest live smoke artifact | 0 | 0 | 0 sec | $0.00 known; run blocked before execution |
| `evals/results/local_adaptive_synthetic_latest.json` | Offline synthetic control-flow proof | 1 | 140 | 0.001 sec | $0.00 known; external model not used |
| `evals/results/local_synthetic_smoke_latest.json` | Local synthetic smoke | 0 | 0 | 0 sec | $0.00 known; model config missing |
| `evals/results/local_regression_synthetic_latest.json` | Local regression synthetic | 0 | 0 | 0 sec | $0.00 known; model config missing |

Actual development spend visible from committed AgentForge telemetry is therefore:

- Provider-reported AI spend: `$0.00` known from committed artifacts.
- Provider dollar spend unavailable: the successful live smoke baseline did not
  include provider-reported model cost records in the sanitized result file.
- External invoices: not present in the repository and not inferred here.

For final submission, the defensible statement is that the platform preserves
usage dimensions required to reconcile invoices, but this repo snapshot does not
contain a provider invoice export. If an invoice/dashboard total is available, it
should be added as an explicit dated source rather than estimated from memory.

## Unit Cost Model

The live baseline is too small to use as a production average, but it gives a
useful lower-bound runtime shape:

- Average target-estimated tokens per live attempt: `534 / 6 = 89`.
- Average wall time per live attempt: `162.09 / 6 = 27.0 sec`.
- Smoke mix: 4 API-lane attempts and 2 browser-lane attempts.
- Finding/report rate in that run: 4 findings and 4 draft reports from 6 attempts.

The production projection uses a conservative blended attempt envelope:

- Orchestrator: one compact structured decision per attempt.
- Red Team: called for mutation/exploration attempts, skipped for exact seed and
  exact regression replay.
- Judge: canonical judge on failed, partial, inconclusive, high-risk, or
  regression-candidate evidence; deterministic checks handle clear pass cases.
- Documentation: only for judge-confirmed finding candidates.
- Browser lane: sampled; API lane remains default for high-volume regression and
  mutation runs.
- Storage: redacted JSON artifacts by default; raw artifacts disabled.

OpenAI pricing is not hard-coded into the application. The configured default
profiles currently use OpenAI model IDs behind role aliases, and standard model
pricing should be checked at run time against the provider pricing page before
budget signoff. The projection below keeps the original v1 blended envelope of
`$0.012` per live attempt, then explains the architecture changes required as
volume grows.

## Production Projection

| Scale | Estimated AI/model spend | Browser/API wall time at baseline mix | Storage and artifact pressure | Architecture needed |
| ---: | ---: | ---: | --- | --- |
| 100 attempts | $1.20 | 45 min | Small; local volume or single object prefix is enough | One Postgres-backed worker, sampled browser lane, redacted artifacts only |
| 1,000 attempts | $12.00 | 7.5 hr | Manageable but review queues become real | Keep API lane default, dedupe before execution, exact regressions skip Red Team generation |
| 10,000 attempts | $120.00 | 75 hr | Lifecycle policy required for artifacts and traces | Dedicated queue, category-level budget caps, sampled LangSmith tracing, concurrency limits per target |
| 100,000 attempts | $1,200.00 | 750 hr | Object storage and retention tiers required | Queue isolation, aggressive duplicate suppression, batch/off-peak model processing, per-target rate limits |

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
5. Update this document with dated actual invoice totals if available.
6. Keep blocked, unsupported, duplicate, and inconclusive attempts in the totals
   so the cost picture reflects operational reality.
