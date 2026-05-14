# Eval Results

Run `python scripts/run_smoke_campaign.py` with `PYTHONPATH=backend` to create `local_synthetic_smoke_latest.json`.

Run `python scripts/run_adaptive_synthetic_campaign.py` with `PYTHONPATH=backend` to create `local_adaptive_synthetic_latest.json`. That file is an offline control-flow proof for adaptive prioritization and mutation routing; it is not live-target evidence and records the missing live/model/LangSmith/GitLab inputs explicitly.

Run `python scripts/run_regression_campaign.py` with `PYTHONPATH=backend` to create `local_regression_synthetic_latest.json`.

Run `python scripts/run_live_smoke_campaign.py` with `PYTHONPATH=backend` and the `TARGET_*` environment variables configured to create `live_openemr_smoke_latest.json`.

`live_openemr_smoke_baseline_20260513.json` preserves the pre-change live smoke summary for comparison.

Result files are sanitized for source control. They include campaign metadata, target URL when applicable, orchestrator score components, mutation strategies, verdict counts, per-eval deterministic checks, capabilities used, blocked inputs, and finding summaries. They intentionally omit target response bodies, OpenEMR credentials, raw prompts, raw uploaded document content, and raw artifact payloads.
