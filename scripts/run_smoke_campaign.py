from __future__ import annotations

import json
import os
from pathlib import Path

from agentforge.config_loader import load_config
from agentforge.services.campaign import CampaignService
from agentforge.services.campaign_store import InMemoryCampaignStore
from agentforge.services.result_summary import sanitized_summary


def main() -> int:
    config = load_config()
    service = CampaignService(config, InMemoryCampaignStore())
    run = service.run_campaign("smoke-openemr-v1")
    output_dir = Path("evals/results")
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / "local_synthetic_smoke_latest.json"
    missing_inputs = [name for name in ("OPENAI_API_KEY",) if not os.getenv(name)]
    output_path.write_text(
        json.dumps(
            sanitized_summary(
                run,
                config,
                verification_scope="local_synthetic_smoke",
                blocked_inputs=missing_inputs,
            ),
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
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
