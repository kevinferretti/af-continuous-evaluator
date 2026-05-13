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
                    for report in latest.reports:
                        if report.finding_id == finding_id:
                            report.approved = approved
                            report.review_state = (
                                "approved_internal"
                                if approved
                                else "rejected_false_positive"
                            )
                    for draft in latest.regression_drafts:
                        if draft.finding_id == finding_id:
                            draft.status = "mr_ready" if approved else "rejected"
                    return latest
            return latest
