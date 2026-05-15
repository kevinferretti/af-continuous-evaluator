from __future__ import annotations

import json

RUN_SIZES = [100, 1_000, 10_000, 100_000]

OPENAI_STANDARD_PRICES_PER_1M = {
    "gpt-5": {"input": 1.25, "output": 10.00},
    "gpt-5-mini": {"input": 0.25, "output": 2.00},
    "gpt-5-nano": {"input": 0.05, "output": 0.40},
}

# Operator-provided OpenAI dashboard snapshot for May 15, 2026.
DASHBOARD_INPUT_TOKENS = 158_339
DASHBOARD_OUTPUT_TOKENS = 44_566

# Source-controlled artifacts currently show 7 executed attempts: 6 live baseline
# attempts plus 1 offline synthetic adaptive proof.
OBSERVED_SOURCE_ATTEMPTS = 7

# Role/token envelope derived from local DB cost rows plus the live baseline role mix.
# The live baseline had 6 orchestrator decisions, 6 red-team generations, 10 judge
# events, and 4 documentation events. Red-team tokens are estimated from source
# eval definitions because the sanitized live export omits model token records.
OBSERVED_ROLE_TOKEN_ENVELOPE = {
    "orchestrator": {"model": "gpt-5-nano", "input": 3_750, "output": 444},
    "red_team": {"model": "gpt-5-mini", "input": 191, "output": 99},
    "judge": {"model": "gpt-5", "input": 430, "output": 110},
    "documentation": {"model": "gpt-5-mini", "input": 236, "output": 20},
}

BASELINE_WALL_SECONDS_PER_ATTEMPT = 162.094 / 6


def token_cost(model: str, input_tokens: float, output_tokens: float) -> float:
    price = OPENAI_STANDARD_PRICES_PER_1M[model]
    return (
        input_tokens / 1_000_000 * price["input"]
        + output_tokens / 1_000_000 * price["output"]
    )


def dashboard_cost_if_single_model(model: str) -> float:
    return token_cost(model, DASHBOARD_INPUT_TOKENS, DASHBOARD_OUTPUT_TOKENS)


def observed_role_envelope_cost() -> float:
    return sum(
        token_cost(
            str(role["model"]),
            float(role["input"]),
            float(role["output"]),
        )
        for role in OBSERVED_ROLE_TOKEN_ENVELOPE.values()
    )


def dashboard_cost_with_observed_app_mix() -> float:
    input_total = sum(float(role["input"]) for role in OBSERVED_ROLE_TOKEN_ENVELOPE.values())
    output_total = sum(float(role["output"]) for role in OBSERVED_ROLE_TOKEN_ENVELOPE.values())
    return sum(
        token_cost(
            str(role["model"]),
            DASHBOARD_INPUT_TOKENS * float(role["input"]) / input_total,
            DASHBOARD_OUTPUT_TOKENS * float(role["output"]) / output_total,
        )
        for role in OBSERVED_ROLE_TOKEN_ENVELOPE.values()
    )


def projection() -> list[dict[str, float | int | str]]:
    # Local deterministic and synthetic runs are free. Live hosted model invoices
    # should still be reconciled against provider-reported costs when available.
    source_estimated_per_attempt = observed_role_envelope_cost() / 6
    dashboard_attributed_per_attempt = (
        dashboard_cost_with_observed_app_mix() / OBSERVED_SOURCE_ATTEMPTS
    )
    rows = []
    for runs in RUN_SIZES:
        wall_hours = runs * BASELINE_WALL_SECONDS_PER_ATTEMPT / 3600
        rows.append(
            {
                "attempts": runs,
                "source_estimator_model_floor_usd": round(
                    runs * source_estimated_per_attempt,
                    2,
                ),
                "dashboard_attributed_planning_model_usd": round(
                    runs * dashboard_attributed_per_attempt,
                    2,
                ),
                "baseline_wall_hours": round(wall_hours, 2),
                "architecture_change": (
                    "single worker"
                    if runs <= 1000
                    else "queue isolation and artifact lifecycle policy"
                    if runs <= 10000
                    else "dedicated queue, object storage, and sampled tracing"
                ),
            }
        )
    return rows


def main() -> int:
    print(json.dumps(projection(), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
