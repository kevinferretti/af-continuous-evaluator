from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path

from agentforge.config_loader import load_config
from agentforge.services.campaign import CampaignService
from agentforge.services.campaign_store import InMemoryCampaignStore
from agentforge.services.result_summary import sanitized_summary

REQUIRED_ENV = ("TARGET_BASE_URL", "TARGET_USERNAME", "TARGET_PASSWORD")


def main() -> int:
    output_dir = Path("evals/results")
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / "live_openemr_smoke_latest.json"
    missing = [name for name in REQUIRED_ENV if not os.getenv(name)]
    if missing:
        output_path.write_text(
            json.dumps(
                {
                    "generated_at": datetime.now(UTC).isoformat(),
                    "verification_scope": "live_openemr_smoke",
                    "status": "blocked",
                    "reason": "missing_target_env",
                    "blocked_inputs": missing,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
            newline="\n",
        )
        print(
            json.dumps(
                {
                    "status": "blocked",
                    "reason": "missing_target_env",
                    "missing": missing,
                },
                indent=2,
            )
        )
        return 2

    config = load_config()
    service = CampaignService(config, InMemoryCampaignStore(), execution_mode="live")
    run = service.run_campaign("smoke-openemr-v1")
    output_path.write_text(
        json.dumps(
            sanitized_summary(
                run,
                config,
                verification_scope="live_openemr_smoke",
                blocked_inputs=[
                    name
                    for name in (
                        "OPENAI_API_KEY",
                        "LANGSMITH_API_KEY",
                        "GITLAB_TOKEN",
                    )
                    if not os.getenv(name)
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
                "findings": len(run.findings),
                "reports": len(run.reports),
                "result_path": str(output_path),
            },
            indent=2,
        )
    )
    return 0 if run.attempts else 1


if __name__ == "__main__":
    raise SystemExit(main())
