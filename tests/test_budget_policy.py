from __future__ import annotations

import pytest

from adflow.budget_policy import check_budget_at_launch, evaluate_caps, total_daily_spend
from adflow.errors import BudgetPolicyError
from adflow.spec import (
    Ad,
    AdSet,
    BudgetPolicy,
    Campaign,
    Creative,
    Plan,
    Targeting,
)


def _make_plan(daily_budgets: list[float], daily_cap: float | None = None, lifetime_cap: float | None = None) -> Plan:
    adsets = []
    for i, budget in enumerate(daily_budgets):
        adsets.append(
            AdSet(
                name=f"AdSet {i}",
                daily_budget=budget,
                targeting=Targeting(geos=["US"]),
                ads=[Ad(name=f"Ad {i}", creative_ref="hero")],
            )
        )
    return Plan(
        plan_name="test",
        platform="meta",
        account_id="act_123",
        budget_policy=BudgetPolicy(
            daily_cap=daily_cap,
            lifetime_cap=lifetime_cap,
            currency="USD",
        ),
        campaigns=[Campaign(name="C1", adsets=adsets)],
        creatives={
            "hero": Creative(
                image_path="test.png",
                primary_text="Test",
                headline="Test",
                url="https://example.com",
            )
        },
    )


class TestTotalDailySpend:
    def test_single_adset(self) -> None:
        plan = _make_plan([50.0])
        assert total_daily_spend(plan) == 50.0

    def test_multiple_adsets(self) -> None:
        plan = _make_plan([50.0, 75.0, 100.0])
        assert total_daily_spend(plan) == 225.0


class TestEvaluateCaps:
    def test_within_daily_cap(self) -> None:
        plan = _make_plan([50.0], daily_cap=100.0)
        violations = evaluate_caps(plan.budget_policy, plan)
        assert violations == []

    def test_exceeds_daily_cap(self) -> None:
        plan = _make_plan([150.0], daily_cap=100.0)
        violations = evaluate_caps(plan.budget_policy, plan)
        assert len(violations) == 1
        assert "exceeds daily cap" in violations[0]

    def test_exceeds_lifetime_cap(self) -> None:
        plan = _make_plan([200.0], lifetime_cap=100.0)
        violations = evaluate_caps(plan.budget_policy, plan)
        assert len(violations) == 1
        assert "exceeds lifetime cap" in violations[0]

    def test_no_caps(self) -> None:
        plan = _make_plan([10000.0])
        violations = evaluate_caps(plan.budget_policy, plan)
        assert violations == []


class TestCheckBudgetAtLaunch:
    def test_passes_within_cap(self) -> None:
        plan = _make_plan([50.0], daily_cap=100.0)
        check_budget_at_launch(plan.budget_policy, plan)  # should not raise

    def test_raises_on_violation(self) -> None:
        plan = _make_plan([150.0], daily_cap=100.0)
        with pytest.raises(BudgetPolicyError, match="Budget policy violation"):
            check_budget_at_launch(plan.budget_policy, plan)
