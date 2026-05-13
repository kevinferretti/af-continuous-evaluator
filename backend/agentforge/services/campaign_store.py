from __future__ import annotations

from threading import RLock

from agentforge.models import CampaignRun, FindingState


class InMemoryCampaignStore:
    def __init__(self) -> None:
        self.runs: list[CampaignRun] = []
        self._lock = RLock()

    def save(self, run: CampaignRun) -> None:
        with self._lock:
            self.runs = [existing for existing in self.runs if existing.id != run.id]
            self.runs.append(run)

    def latest(self) -> CampaignRun | None:
        with self._lock:
            return self.runs[-1] if self.runs else None

    def all(self) -> list[CampaignRun]:
        with self._lock:
            return list(self.runs)

    def review_finding(self, finding_id: str, approved: bool) -> CampaignRun | None:
        with self._lock:
            latest = self.latest()
            if latest is None:
                return None
            for finding in latest.findings:
                if finding.id == finding_id:
                    finding.state = (
                        FindingState.approved_internal
                        if approved
                        else FindingState.rejected_false_positive
                    )
                    return latest
            return latest
