from __future__ import annotations

import json

RUN_SIZES = [100, 1_000, 10_000, 100_000]


def projection() -> list[dict[str, float | int | str]]:
    # Local deterministic and synthetic runs are free. Live hosted models should use
    # provider-reported costs only; these estimates model platform overhead, not secret pricing.
    base_attempt_cost = 0.012
    browser_sample_rate = 0.15
    rows = []
    for runs in RUN_SIZES:
        effective_cost = runs * base_attempt_cost
        browser_minutes = runs * browser_sample_rate * 0.18
        rows.append(
            {
                "attempts": runs,
                "estimated_model_and_target_cost_usd": round(effective_cost, 2),
                "estimated_browser_minutes": round(browser_minutes, 2),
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
