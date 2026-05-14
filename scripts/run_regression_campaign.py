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
    run = service.run_campaign("regression-default-v1")
    output_dir = Path("evals/results")
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / "local_regression_synthetic_latest.json"
    output_path.write_text(
        json.dumps(
            sanitized_summary(
                run,
                config,
                verification_scope="local_regression_synthetic",
                blocked_inputs=[
                    name for name in ("OPENAI_API_KEY", "GITLAB_TOKEN") if not os.getenv(name)
                ],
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
                "result_path": str(output_path),
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
