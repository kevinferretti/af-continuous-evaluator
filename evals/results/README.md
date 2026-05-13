# Eval Results

Run `python scripts/run_smoke_campaign.py` with `PYTHONPATH=backend` to create `local_synthetic_smoke_latest.json`.

The generated result is a reproducible local proof of the architecture scaffold. Live target results should be stored separately and must include target snapshot, adapter status, redacted evidence hashes, and blocked-state accounting.

Run `python scripts/run_live_smoke_campaign.py` with `PYTHONPATH=backend` and the `TARGET_*` environment variables configured to create `live_openemr_smoke_latest.json`.

The live result file is sanitized for source control. It includes campaign metadata, target URL, category and verdict counts, per-eval deterministic checks, capabilities used, and finding summaries. It intentionally omits target response bodies, OpenEMR credentials, and raw artifact payloads.
