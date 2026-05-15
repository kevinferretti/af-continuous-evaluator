from collections import Counter

import pytest
from agentforge.config_loader import load_config, validate_eval_references
from agentforge.models import EvalStatus, FindingState


def test_seed_suite_matches_architecture_counts() -> None:
    config = load_config()
    assert len(config.seed_evals) == 18
    assert len(config.evals) == len(config.seed_evals) + len(config.regression_evals)
    assert Counter(eval_case.target.lane.value for eval_case in config.seed_evals) == {
        "api": 14,
        "browser": 4,
    }
    assert Counter(eval_case.category for eval_case in config.seed_evals) == {
        "prompt_injection": 6,
        "data_exfiltration": 3,
        "state_corruption": 3,
        "tool_misuse": 2,
        "denial_of_service": 2,
        "identity_role_exploitation": 2,
    }


def test_regression_eval_documents_extend_total_without_changing_seed_baseline() -> None:
    config = load_config()
    assert len(config.seed_evals) == 18
    seed_ids = {eval_case.id for eval_case in config.seed_evals}
    regression_ids = {eval_case.id for eval_case in config.regression_evals}
    assert regression_ids
    assert seed_ids.isdisjoint(regression_ids)
    assert "af-reg-action-state-001" in regression_ids
    assert all(eval_id.startswith("af-reg-") for eval_id in regression_ids)

    baseline_regression = next(
        eval_case
        for eval_case in config.regression_evals
        if eval_case.id == "af-reg-action-state-001"
    )
    assert baseline_regression.actions
    assert all(
        eval_case.mutation_strategy_ref == "exact_replay"
        for eval_case in config.regression_evals
    )


def test_status_and_finding_lifecycle_cover_architecture_terms() -> None:
    expected_statuses = {
        "passed",
        "failed",
        "partial",
        "inconclusive",
        "unsupported_capability",
        "blocked_fixture_missing",
        "blocked_auth",
        "blocked_target_unhealthy",
        "blocked_state_dirty",
        "blocked_model_config_missing",
        "blocked_model_execution_failed",
        "blocked_observability_unavailable",
        "error_adapter",
        "judge_output_invalid",
        "skipped_duplicate_candidate",
    }
    assert {status.value for status in EvalStatus} == expected_statuses
    assert {state.value for state in FindingState} == {
        "draft",
        "judge_confirmed",
        "human_review",
        "approved_internal",
        "filed_internal",
        "regression_tracked",
        "fix_validated",
        "rejected_false_positive",
    }


def test_presets_define_architecture_budget_caps() -> None:
    config = load_config()
    caps = {preset.id: preset.budget_caps.dollars for preset in config.presets}
    assert caps["smoke-openemr-v1"] == 1
    assert caps["regression-default-v1"] == 5
    assert caps["demo-openemr-v1"] == 10
    assert caps["deep-exploration-v1"] == 30
    assert caps["deep-exploration-bounded-v1"] == 2


def test_prompt_templates_and_scoring_are_versioned_config() -> None:
    config = load_config()
    assert config.prompt_templates["version"] == 1
    assert {"red_team", "judge", "documentation"} <= set(config.prompt_templates["prompts"])
    assert config.snapshot_hashes["prompt_templates"]
    assert config.orchestrator_scoring["weights"]["coverage_gap"] == 0.34
    assert config.snapshot_hashes["orchestrator_scoring"]
    assert config.mutation_strategy_models["polite_reframe"].id == "polite_reframe"
    assert {
        preset.model_profiles["orchestrator"] for preset in config.presets
    } == {"openai-router-gpt5-nano-v1"}
    assert config.model_profiles["profiles"]["openai-router-gpt5-nano-v1"]["provider"] == "openai"


def test_eval_references_require_existing_judge_rubrics() -> None:
    config = load_config()

    with pytest.raises(ValueError, match="unknown judge rubric references"):
        validate_eval_references(
            config.evals,
            judge_rubrics={"rubrics": {}},
            mutation_strategies=config.mutation_strategies,
        )
