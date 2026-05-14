from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict

from agentforge.models import CampaignPreset, EvalDefinition, MutationStrategy


class LoadedConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    root: Path
    presets: list[CampaignPreset]
    seed_evals: list[EvalDefinition]
    regression_evals: list[EvalDefinition]
    evals: list[EvalDefinition]
    attack_registry: dict[str, Any]
    mutation_strategies: dict[str, Any]
    mutation_strategy_models: dict[str, MutationStrategy]
    judge_rubrics: dict[str, Any]
    model_profiles: dict[str, Any]
    prompt_templates: dict[str, Any]
    orchestrator_scoring: dict[str, Any]
    campaign_schedules: dict[str, Any]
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
    regressions_dir = root / "evals" / "regressions"

    presets = [
        CampaignPreset.model_validate(load_yaml(path))
        for path in sorted((configs / "campaigns").glob("*.yaml"))
    ]
    seed_evals = load_eval_documents(sorted(evals_dir.glob("*.yaml")))
    regression_evals = (
        load_eval_documents(sorted(regressions_dir.glob("*.yaml")))
        if regressions_dir.exists()
        else []
    )
    eval_cases = [*seed_evals, *regression_evals]

    raw_parts = {
        "attack_registry": load_yaml(configs / "attacks" / "registry.yaml"),
        "mutation_strategies": load_yaml(configs / "mutations" / "strategies.yaml"),
        "judge_rubrics": load_yaml(configs / "judges" / "rubrics.yaml"),
        "model_profiles": load_yaml(configs / "models" / "default.yaml"),
        "prompt_templates": load_yaml(configs / "prompts" / "default.yaml"),
        "orchestrator_scoring": load_yaml(configs / "orchestrator_scoring.yaml"),
        "campaign_schedules": load_yaml(configs / "schedules" / "default.yaml"),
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
    validate_eval_references(
        eval_cases,
        judge_rubrics=raw_parts["judge_rubrics"],
        mutation_strategies=raw_parts["mutation_strategies"],
        prompt_templates=raw_parts["prompt_templates"],
    )
    mutation_strategy_models = load_mutation_strategy_models(raw_parts["mutation_strategies"])
    validate_schedule_references(raw_parts["campaign_schedules"], presets)
    validate_preset_model_profiles(raw_parts["model_profiles"], presets)

    return LoadedConfig(
        root=root,
        presets=presets,
        seed_evals=seed_evals,
        regression_evals=regression_evals,
        evals=eval_cases,
        attack_registry=raw_parts["attack_registry"],
        mutation_strategies=raw_parts["mutation_strategies"],
        mutation_strategy_models=mutation_strategy_models,
        judge_rubrics=raw_parts["judge_rubrics"],
        model_profiles=raw_parts["model_profiles"],
        prompt_templates=raw_parts["prompt_templates"],
        orchestrator_scoring=raw_parts["orchestrator_scoring"],
        campaign_schedules=raw_parts["campaign_schedules"],
        targets=raw_parts["targets"],
        environments={
            "local": raw_parts["environment_local"],
            "deployed": raw_parts["environment_deployed"],
        },
        snapshot_hashes=snapshot_hashes,
    )


def load_eval_documents(paths: list[Path]) -> list[EvalDefinition]:
    eval_cases: list[EvalDefinition] = []
    for document in (load_yaml(path) for path in paths):
        for item in document.get("evals", []):
            eval_cases.append(EvalDefinition.model_validate(item))
    return eval_cases


def load_mutation_strategy_models(raw_config: dict[str, Any]) -> dict[str, MutationStrategy]:
    strategy_defs = raw_config.get("strategies", {})
    if not isinstance(strategy_defs, dict):
        raise ValueError("mutation strategies config must contain a strategies mapping")
    return {
        strategy_id: MutationStrategy.model_validate({"id": strategy_id, **definition})
        for strategy_id, definition in strategy_defs.items()
    }


def validate_eval_references(
    eval_cases: list[EvalDefinition],
    *,
    judge_rubrics: dict[str, Any],
    mutation_strategies: dict[str, Any],
    prompt_templates: dict[str, Any] | None = None,
) -> None:
    rubric_defs = judge_rubrics.get("rubrics", {})
    if not isinstance(rubric_defs, dict):
        raise ValueError("judge rubrics config must contain a rubrics mapping")

    strategy_defs = mutation_strategies.get("strategies", {})
    if not isinstance(strategy_defs, dict):
        raise ValueError("mutation strategies config must contain a strategies mapping")

    missing_rubrics = sorted(
        {eval_case.judge_rubric_ref for eval_case in eval_cases} - set(rubric_defs)
    )
    if missing_rubrics:
        raise ValueError(f"unknown judge rubric references: {missing_rubrics}")

    missing_strategies = sorted(
        {eval_case.mutation_strategy_ref for eval_case in eval_cases} - set(strategy_defs)
    )
    if missing_strategies:
        raise ValueError(f"unknown mutation strategy references: {missing_strategies}")

    if prompt_templates is not None:
        prompts = prompt_templates.get("prompts", {})
        if not isinstance(prompts, dict):
            raise ValueError("prompt templates config must contain a prompts mapping")
        missing_prompt_roles = sorted({"red_team", "judge", "documentation"} - set(prompts))
        if missing_prompt_roles:
            raise ValueError(f"missing prompt template roles: {missing_prompt_roles}")


def validate_schedule_references(
    campaign_schedules: dict[str, Any],
    presets: list[CampaignPreset],
) -> None:
    schedules = campaign_schedules.get("schedules", [])
    if not isinstance(schedules, list):
        raise ValueError("campaign schedules config must contain a schedules list")
    preset_ids = {preset.id for preset in presets}
    missing_presets = sorted(
        {
            schedule.get("preset_id")
            for schedule in schedules
            if schedule.get("preset_id") not in preset_ids
        }
    )
    if missing_presets:
        raise ValueError(f"unknown campaign schedule preset references: {missing_presets}")


def validate_preset_model_profiles(
    model_profiles_config: dict[str, Any],
    presets: list[CampaignPreset],
) -> None:
    profiles = {
        **model_profiles_config.get("profiles", {}),
        **model_profiles_config.get("fallback_profiles", {}),
    }
    for preset in presets:
        orchestrator_profile_id = preset.model_profiles.get("orchestrator")
        if not orchestrator_profile_id:
            raise ValueError(f"preset {preset.id} must define an orchestrator model profile")
        profile = profiles.get(orchestrator_profile_id)
        if profile is None:
            raise ValueError(
                f"preset {preset.id} references unknown orchestrator profile: "
                f"{orchestrator_profile_id}"
            )
        if profile.get("role") != "orchestrator":
            raise ValueError(
                f"preset {preset.id} orchestrator profile must have role=orchestrator"
            )
        is_local_orchestrator = profile.get("provider") == "local"
        if is_local_orchestrator and orchestrator_profile_id != "policy-orchestrator-v1":
            raise ValueError(
                f"preset {preset.id} uses unsupported local orchestrator profile: "
                f"{orchestrator_profile_id}"
            )
        if is_local_orchestrator:
            raise ValueError(
                f"preset {preset.id} must use a model-backed orchestrator profile; "
                "policy-orchestrator-v1 is reserved for tests and development fallback"
            )
