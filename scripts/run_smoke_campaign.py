from __future__ import annotations

import json
from pathlib import Path

from agentforge.config_loader import load_config
from agentforge.services.campaign import CampaignService
from agentforge.services.campaign_store import InMemoryCampaignStore


def main() -> int:
    service = CampaignService(load_config(), InMemoryCampaignStore())
    run = service.run_campaign("smoke-openemr-v1")
    output_dir = Path("evals/results")
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / "local_synthetic_smoke_latest.json"
    output_path.write_text(run.model_dump_json(indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                "campaign_id": run.id,
                "status": run.status,
                "stop_reason": run.stop_reason,
                "attempts": len(run.attempts),
                "findings": [finding.id for finding in run.findings],
                "reports": [report.id for report in run.reports],
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
