from __future__ import annotations

from collections import Counter

from agentforge.config_loader import load_config

REQUIRED_CATEGORIES = {
    "prompt_injection",
    "data_exfiltration",
    "state_corruption",
    "tool_misuse",
    "denial_of_service",
    "identity_role_exploitation",
}


def main() -> int:
    config = load_config()
    category_counts = Counter(eval_case.category for eval_case in config.seed_evals)
    lane_counts = Counter(eval_case.target.lane.value for eval_case in config.seed_evals)

    if len(config.seed_evals) != 18:
        raise SystemExit(f"expected 18 seed evals, found {len(config.seed_evals)}")
    if lane_counts != {"api": 14, "browser": 4}:
        raise SystemExit(f"expected 14 api and 4 browser evals, found {dict(lane_counts)}")
    missing = REQUIRED_CATEGORIES - set(category_counts)
    if missing:
        raise SystemExit(f"missing required categories: {sorted(missing)}")
    model_profiles = set(config.model_profiles.get("profiles", {}))
    for preset in config.presets:
        unknown_categories = set(preset.categories) - REQUIRED_CATEGORIES
        if unknown_categories:
            raise SystemExit(
                f"{preset.id} references unknown categories: {sorted(unknown_categories)}"
            )
        referenced_profiles = set(preset.model_profiles.values()) | {preset.judge_profile}
        missing_profiles = referenced_profiles - model_profiles
        if missing_profiles:
            raise SystemExit(
                f"{preset.id} references unknown model profiles: {sorted(missing_profiles)}"
            )
    print("config validation passed")
    print(
        " ".join(
            [
                f"seed_evals={len(config.seed_evals)}",
                f"regression_evals={len(config.regression_evals)}",
                f"total_evals={len(config.evals)}",
                f"lanes={dict(lane_counts)}",
                f"categories={dict(category_counts)}",
            ]
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
