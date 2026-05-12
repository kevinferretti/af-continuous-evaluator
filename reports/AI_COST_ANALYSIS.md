# AgentForge AI Cost Analysis

This cost analysis uses provider-reported cost when a live provider returns it. If a provider does not return dollar cost, AgentForge records token usage and marks dollar cost unavailable instead of inventing a price.

| Scale | Estimated live attempt cost | Browser minutes | Architecture note |
| ---: | ---: | ---: | --- |
| 100 attempts | $1.20 | 2.70 | A single Postgres-backed worker and sampled browser lane are sufficient. |
| 1,000 attempts | $12.00 | 27.00 | Keep API lane as the default, dedupe before execution, and persist only redacted artifacts. |
| 10,000 attempts | $120.00 | 270.00 | Add stricter queue isolation, artifact lifecycle policies, and category-level budget ceilings. |
| 100,000 attempts | $1,200.00 | 2,700.00 | Use a dedicated queue, object storage, aggressive duplicate suppression, sampled tracing, and per-target concurrency caps. |

The numbers are planning estimates for the platform envelope. Production invoices must be calculated from `cost_usage_records`, grouped by campaign, agent role, model, lane, replay count, and judge escalation count.
