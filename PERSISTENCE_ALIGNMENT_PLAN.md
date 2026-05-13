# Persistence Alignment Plan

Created: 2026-05-13

## Decision

Campaign execution now records immutable config and eval snapshot hashes on each
`CampaignRun`, but the active API path still uses `InMemoryCampaignStore`.
Wiring the SQLAlchemy tables into campaign storage is deferred so orchestration,
judge routing, review states, and snapshot semantics can land without mixing in a
storage migration.

## Follow-Up Scope

- Add a SQLAlchemy-backed campaign store implementing the current store methods.
- Persist `CampaignRun.config_snapshot_hashes` and `CampaignRun.eval_snapshot_hashes`
  on `campaign_runs` or a linked snapshot table.
- Persist campaign events, attempts, verdicts, finding candidates, report drafts,
  regression drafts, and review transitions in one transaction boundary per step.
- Keep the in-memory store as a test fixture or local fallback only.
- Add migration coverage and an API compatibility test that reads a campaign from
  the durable store after process restart.
