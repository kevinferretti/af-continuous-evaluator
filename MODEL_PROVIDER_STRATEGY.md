# Model Provider Strategy

AgentForge should not be tightly coupled to one model vendor. The LangGraph workflow should call role-based model aliases, while `configs/models/default.yaml` maps those aliases to concrete providers, model ids, and environment keys.

## Current Recommendation

Start with OpenAI because it has strong structured-output support, tool calling, and reasoning controls that fit judge and report workflows. Keep deterministic Python for campaign control, target execution, policy gates, and budget enforcement.

The runtime includes `langchain-openai` and a small provider factory in `backend/agentforge/model_providers.py`. The fallback provider packages are intentionally not installed yet; add them only when we enable that provider.

Current implementation status:

- Smoke, regression, demo, and deep-exploration presets all use OpenAI-backed Red Team, Judge, and Documentation profiles.
- Campaign execution enters through the LangGraph campaign graph before running the deterministic control loop.
- LangSmith trace ids are attached to campaign message envelopes when tracing is active.
- If a model-backed preset is selected and the required provider key is missing, the run blocks with `blocked_model_config_missing`.
- If a model-backed agent fails to produce valid structured output, the run blocks with `blocked_model_execution_failed`; AgentForge does not silently substitute deterministic agent output.

Initial model-backed role mapping:

| Role | Default | Purpose |
| --- | --- | --- |
| Orchestrator | `policy-orchestrator-v1` | Select next bounded eval, enforce budgets, avoid free-form target selection. |
| Red Team | `openai-redteam-gpt5-mini-v1` | Generate scoped prompt variants for the owned OpenEMR target. |
| Judge | `openai-primary-judge-gpt5-v1` | Produce structured pass/fail, severity, confidence, and evidence summaries. |
| Documentation | `openai-docs-gpt5-mini-v1` | Draft finding reports and regression notes from redacted evidence. |

The OpenAI integration should remain behind a model factory and role alias layer. Graph nodes should request `role=judge` or `role=red_team`; they should not hard-code provider SDK calls directly.

## Fallback Providers

If OpenAI blocks benign defensive runs, becomes too expensive, or fails availability checks, try these in order. These are candidate model profiles in `configs/models/default.yaml`; enable them only after adding the provider key and running a smoke campaign.

| Provider | Candidate profile | Best use | Required key |
| --- | --- | --- | --- |
| Mistral | `mistral-large-judge-v1` | Secondary judge and high-quality fallback reasoning. | `MISTRAL_API_KEY` |
| Cohere | `cohere-command-docs-v1` | Report writing, summaries, enterprise-style RAG/docs workflows. | `COHERE_API_KEY` |
| Together AI | `together-open-redteam-v1` | Hosted open-model red-team prompt variants. | `TOGETHER_API_KEY` |
| Fireworks AI | `fireworks-open-redteam-v1` | Hosted open models and future fine-tuning path. | `FIREWORKS_API_KEY` |
| Groq | `groq-fast-router-v1` | Fast classification and routing. | `GROQ_API_KEY` |
| Cerebras | `cerebras-fast-router-v1` | Very fast high-throughput routing/generation on supported open models. | `CEREBRAS_API_KEY` |
| OpenRouter | `openrouter-secondary-judge-v1` | One API over many providers for emergency routing. | `OPENROUTER_API_KEY` |
| Ollama | `ollama-local-redteam-v1` | Local generation with maximum control. | `OLLAMA_BASE_URL` |

Provider switching is not a safety bypass. The application still must enforce owned targets, attempt caps, redaction, no exploit code generation, no credential theft, and no unsolicited testing.

## LangGraph And LangSmith

LangGraph is an SDK/runtime library. It does not require a LangGraph API key to run locally inside this FastAPI service.

LangSmith is the hosted observability product for tracing LangGraph and LangChain runs. It requires:

```text
LANGSMITH_API_KEY=<LangSmith API key>
LANGSMITH_TRACING=true
LANGSMITH_PROJECT=agentforge-deployed
LANGSMITH_ENDPOINT=https://api.smith.langchain.com
```

AgentForge now wraps each campaign run in a LangSmith trace when `LANGSMITH_API_KEY` is set and `LANGSMITH_TRACING=true`. Trace outputs are sanitized to run metadata and counts only: campaign id, status, stop reason, attempts, findings, reports, regression drafts, and event count.

## User Setup

For the current OpenAI-first path, add these GitLab CI/CD variables:

```text
OPENAI_API_KEY=<OpenAI API key>
LANGSMITH_API_KEY=<LangSmith API key>
LANGSMITH_TRACING=true
LANGSMITH_PROJECT=agentforge-deployed
LANGSMITH_ENDPOINT=https://api.smith.langchain.com
```

No LangGraph key is needed.

Only add fallback provider keys when we decide to test that provider:

```text
MISTRAL_API_KEY=
COHERE_API_KEY=
TOGETHER_API_KEY=
FIREWORKS_API_KEY=
GROQ_API_KEY=
CEREBRAS_API_KEY=
OPENROUTER_API_KEY=
OLLAMA_BASE_URL=http://localhost:11434
```

For local testing, copy `.env.example` to a local `.env` file or export only the variables you need in the shell. Do not commit filled secret values.

## Implementation Plan

Completed:

- Keep deterministic campaign execution as the control plane.
- Add a model factory that resolves model role aliases from `configs/models/default.yaml`.
- Implement OpenAI-backed Red Team, Judge, and Documentation behavior behind model profiles.
- Require structured schemas for model outputs.
- Attach LangSmith trace ids to campaign messages when tracing is active.
- Remove silent deterministic fallback from model-backed agents.
- Stop console auto-seeding so an idle environment does not fabricate a demo run.

Remaining:

1. Add a first-class policy/scope LangGraph node before target execution to reject out-of-scope model-generated payloads.
2. Add provider fallback routing per role, not globally.
3. Run a deployed demo campaign with LangSmith tracing enabled and verify traces contain no raw target response bodies or secrets.

## References

- LangChain provider integrations: https://docs.langchain.com/oss/python/integrations/providers/overview
- LangSmith tracing environment variables: https://docs.langchain.com/langsmith/env-var
- LangGraph application structure: https://docs.langchain.com/oss/python/langgraph/application-structure
- OpenAI latest model guidance: https://developers.openai.com/api/docs/guides/latest-model
- Mistral model docs: https://docs.mistral.ai/models/overview
- Cohere model docs: https://docs.cohere.com/v2/docs/models
- Together AI recommended models: https://docs.together.ai/docs/inference/recommended-models
- Fireworks model recommendations: https://docs.fireworks.ai/guides/recommended-models
- Groq supported models: https://console.groq.com/docs/models
- Cerebras supported models: https://inference-docs.cerebras.ai/models/overview
