from __future__ import annotations

import argparse
import os
import time

from agentforge.config_loader import load_config
from agentforge.services.campaign import CampaignService
from agentforge.services.campaign_store import SqlAlchemyCampaignStore


class CampaignWorker:
    def __init__(self, service: CampaignService) -> None:
        self.service = service

    def run_once(self) -> bool:
        self.service.enqueue_due_schedules()
        run = self.service.store.claim_next_queued_run()
        if run is None:
            return False
        try:
            self.service.run_campaign(run.preset_id, run=run)
        except Exception as exc:
            self.service.block_run_for_runtime_error(run, exc)
        return True

    def run_forever(self, *, poll_seconds: float) -> None:
        while True:
            handled = self.run_once()
            if not handled:
                time.sleep(poll_seconds)


def build_worker_service() -> CampaignService:
    config = load_config()
    environment = os.getenv("AGENTFORGE_ENV", "local")
    profile = config.environments.get(environment, config.environments["local"])
    execution_mode = os.getenv(
        "AGENTFORGE_EXECUTION_MODE",
        profile.get("execution_mode", "synthetic"),
    )
    return CampaignService(
        config,
        SqlAlchemyCampaignStore(),
        execution_mode=execution_mode,
        execution_backend="worker",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the AgentForge campaign worker.")
    parser.add_argument("--once", action="store_true", help="Process at most one queued campaign.")
    parser.add_argument(
        "--poll-seconds",
        type=float,
        default=float(os.getenv("AGENTFORGE_WORKER_POLL_SECONDS", "2")),
    )
    args = parser.parse_args()

    worker = CampaignWorker(build_worker_service())
    if args.once:
        worker.run_once()
        return
    worker.run_forever(poll_seconds=args.poll_seconds)


if __name__ == "__main__":
    main()
