from __future__ import annotations

import pytest
from pydantic import ValidationError

from adflow.spec import (
    Ad,
    AdSet,
    BudgetPolicy,
    Campaign,
    Creative,
    Plan,
    Targeting,
)


class TestTargeting:
    def test_valid_targeting(self) -> None:
        t = Targeting(age_min=25, age_max=54, geos=["US"])
        assert t.age_min == 25
        assert t.age_max == 54

    def test_age_min_bounds(self) -> None:
        with pytest.raises(ValidationError):
            Targeting(age_min=12, age_max=54, geos=["US"])

    def test_geos_required(self) -> None:
        with pytest.raises(ValidationError):
            Targeting(age_min=18, age_max=65, geos=[])

    def test_frozen(self) -> None:
        t = Targeting(age_min=25, age_max=54, geos=["US"])
        with pytest.raises(ValidationError):
            t.age_min = 30  # type: ignore[misc]


class TestCreative:
    def test_valid_creative(self) -> None:
        c = Creative(
            image_path="test.png",
            primary_text="Test",
            headline="Test",
            url="https://example.com",
        )
        assert c.type == "image"
        assert c.call_to_action == "LEARN_MORE"

    def test_frozen(self) -> None:
        c = Creative(
            image_path="test.png",
            primary_text="Test",
            headline="Test",
            url="https://example.com",
        )
        with pytest.raises(ValidationError):
            c.primary_text = "Changed"  # type: ignore[misc]


class TestBudgetPolicy:
    def test_valid_policy(self) -> None:
        bp = BudgetPolicy(daily_cap=500.0, lifetime_cap=15000.0)
        assert bp.currency == "USD"

    def test_no_caps(self) -> None:
        bp = BudgetPolicy()
        assert bp.daily_cap is None
        assert bp.lifetime_cap is None

    def test_negative_cap_rejected(self) -> None:
        with pytest.raises(ValidationError):
            BudgetPolicy(daily_cap=-100.0)


class TestPlan:
    def test_valid_plan(self, sample_plan: Plan) -> None:
        assert sample_plan.plan_name == "test-plan"
        assert sample_plan.platform == "meta"

    def test_platform_literal(self) -> None:
        with pytest.raises(ValidationError):
            Plan(
                plan_name="test",
                platform="tiktok",  # type: ignore[arg-type]
                account_id="act_123",
                budget_policy=BudgetPolicy(),
                campaigns=[
                    Campaign(
                        name="C",
                        adsets=[
                            AdSet(
                                name="AS",
                                daily_budget=10.0,
                                targeting=Targeting(geos=["US"]),
                                ads=[Ad(name="A", creative_ref="x")],
                            )
                        ],
                    )
                ],
                creatives={},
            )

    def test_campaigns_required(self) -> None:
        with pytest.raises(ValidationError):
            Plan(
                plan_name="test",
                platform="meta",
                account_id="act_123",
                budget_policy=BudgetPolicy(),
                campaigns=[],
                creatives={},
            )

    def test_frozen(self, sample_plan: Plan) -> None:
        with pytest.raises(ValidationError):
            sample_plan.plan_name = "changed"  # type: ignore[misc]
