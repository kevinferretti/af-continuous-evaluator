from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any
from uuid import uuid4

from agentforge.models import ArtifactRecord


class ArtifactStore:
    def __init__(self, root: Path | str) -> None:
        self.root = Path(root)

    def persist_json(
        self,
        logical_path: str,
        payload: dict[str, Any],
        *,
        redacted: bool = True,
        media_type: str = "application/json",
    ) -> ArtifactRecord:
        encoded = json.dumps(payload, sort_keys=True, indent=2, default=str).encode("utf-8")
        digest = hashlib.sha256(encoded).hexdigest()
        physical = self.root / "sha256" / digest[0:2] / digest[2:4] / f"{digest}.json"
        physical.parent.mkdir(parents=True, exist_ok=True)
        physical.write_bytes(encoded)
        return ArtifactRecord(
            id=f"artifact-{uuid4().hex[:12]}",
            logical_path=logical_path,
            physical_path=str(physical),
            sha256=digest,
            redacted=redacted,
            media_type=media_type,
        )
