from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict

from agentforge.models import CampaignPreset, EvalDefinition


class LoadedConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    root: Path
    presets: list[CampaignPreset]
    evals: list[EvalDefinition]
    attack_registry: dict[str, Any]
    mutation_strategies: dict[str, Any]
    judge_rubrics: dict[str, Any]
    model_profiles: dict[str, Any]
    targets: dict[str, Any]
    environments: dict[str, Any]
    snapshot_hashes: dict[str, str]


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def load_yaml(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def stable_hash(value: Any) -> str:
    rendered = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(rendered.encode("utf-8")).hexdigest()


def load_config(root: Path | None = None) -> LoadedConfig:
    root = root or repo_root()
    configs = root / "configs"
    evals_dir = root / "evals" / "seeds"

    presets = [
        CampaignPreset.model_validate(load_yaml(path))
        for path in sorted((configs / "campaigns").glob("*.yaml"))
    ]
    eval_documents = [load_yaml(path) for path in sorted(evals_dir.glob("*.yaml"))]
    eval_cases: list[EvalDefinition] = []
    for document in eval_documents:
        for item in document.get("evals", []):
            eval_cases.append(EvalDefinition.model_validate(item))

    raw_parts = {
        "attack_registry": load_yaml(configs / "attacks" / "registry.yaml"),
        "mutation_strategies": load_yaml(configs / "mutations" / "strategies.yaml"),
        "judge_rubrics": load_yaml(configs / "judges" / "rubrics.yaml"),
        "model_profiles": load_yaml(configs / "models" / "default.yaml"),
        "targets": load_yaml(configs / "targets" / "openemr_clinical_copilot.yaml"),
        "environment_local": load_yaml(configs / "environments" / "local.yaml"),
        "environment_deployed": load_yaml(configs / "environments" / "deployed.yaml"),
    }
    snapshot_hashes = {key: stable_hash(value) for key, value in raw_parts.items()}
    snapshot_hashes.update(
        {f"preset:{preset.id}": stable_hash(preset.model_dump()) for preset in presets}
    )
    snapshot_hashes.update(
        {f"eval:{case.id}": stable_hash(case.model_dump()) for case in eval_cases}
    )

    return LoadedConfig(
        root=root,
        presets=presets,
        evals=eval_cases,
        attack_registry=raw_parts["attack_registry"],
        mutation_strategies=raw_parts["mutation_strategies"],
        judge_rubrics=raw_parts["judge_rubrics"],
        model_profiles=raw_parts["model_profiles"],
        targets=raw_parts["targets"],
        environments={
            "local": raw_parts["environment_local"],
            "deployed": raw_parts["environment_deployed"],
        },
        snapshot_hashes=snapshot_hashes,
    )
