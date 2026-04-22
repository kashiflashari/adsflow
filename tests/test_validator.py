from __future__ import annotations

import pytest

from adflow.errors import ValidationError
from adflow.spec import (
    Ad,
    AdSet,
    BudgetPolicy,
    Campaign,
    Creative,
    Plan,
    Targeting,
)
from adflow.validator import validate_or_raise, validate_plan


def _make_plan(**overrides: object) -> Plan:
    """Helper to build a plan with defaults."""
    defaults = {
        "plan_name": "test",
        "platform": "meta",
        "account_id": "act_123",
        "budget_policy": BudgetPolicy(daily_cap=500.0, currency="USD"),
        "campaigns": [
            Campaign(
                name="Campaign 1",
                adsets=[
                    AdSet(
                        name="AdSet 1",
                        daily_budget=50.0,
                        targeting=Targeting(geos=["US"]),
                        ads=[Ad(name="Ad 1", creative_ref="hero")],
                    ),
                ],
            ),
        ],
        "creatives": {
            "hero": Creative(
                image_path="test.png",
                primary_text="Test",
                headline="Test",
                url="https://example.com",
            ),
        },
    }
    defaults.update(overrides)
    return Plan(**defaults)  # type: ignore[arg-type]


class TestValidatePlan:
    def test_valid_plan(self) -> None:
        plan = _make_plan()
        errors = validate_plan(plan)
        assert errors == []

    def test_missing_creative_ref(self) -> None:
        plan = _make_plan(
            campaigns=[
                Campaign(
                    name="C1",
                    adsets=[
                        AdSet(
                            name="AS1",
                            daily_budget=50.0,
                            targeting=Targeting(geos=["US"]),
                            ads=[Ad(name="A1", creative_ref="nonexistent")],
                        ),
                    ],
                ),
            ],
        )
        errors = validate_plan(plan)
        assert any("nonexistent" in e for e in errors)

    def test_duplicate_campaign_names(self) -> None:
        plan = _make_plan(
            campaigns=[
                Campaign(
                    name="Same Name",
                    adsets=[
                        AdSet(
                            name="AS1",
                            daily_budget=50.0,
                            targeting=Targeting(geos=["US"]),
                            ads=[Ad(name="A1", creative_ref="hero")],
                        ),
                    ],
                ),
                Campaign(
                    name="Same Name",
                    adsets=[
                        AdSet(
                            name="AS2",
                            daily_budget=50.0,
                            targeting=Targeting(geos=["US"]),
                            ads=[Ad(name="A2", creative_ref="hero")],
                        ),
                    ],
                ),
            ],
        )
        errors = validate_plan(plan)
        assert any("Duplicate campaign" in e for e in errors)

    def test_duplicate_adset_names_in_campaign(self) -> None:
        plan = _make_plan(
            campaigns=[
                Campaign(
                    name="C1",
                    adsets=[
                        AdSet(
                            name="Same",
                            daily_budget=25.0,
                            targeting=Targeting(geos=["US"]),
                            ads=[Ad(name="A1", creative_ref="hero")],
                        ),
                        AdSet(
                            name="Same",
                            daily_budget=25.0,
                            targeting=Targeting(geos=["US"]),
                            ads=[Ad(name="A2", creative_ref="hero")],
                        ),
                    ],
                ),
            ],
        )
        errors = validate_plan(plan)
        assert any("Duplicate adset" in e for e in errors)

    def test_age_min_greater_than_max(self) -> None:
        plan = _make_plan(
            campaigns=[
                Campaign(
                    name="C1",
                    adsets=[
                        AdSet(
                            name="AS1",
                            daily_budget=50.0,
                            targeting=Targeting(
                                age_min=55, age_max=25, geos=["US"]
                            ),
                            ads=[Ad(name="A1", creative_ref="hero")],
                        ),
                    ],
                ),
            ],
        )
        errors = validate_plan(plan)
        assert any("age_min" in e for e in errors)

    def test_budget_cap_exceeded(self) -> None:
        plan = _make_plan(
            budget_policy=BudgetPolicy(daily_cap=10.0, currency="USD"),
        )
        errors = validate_plan(plan)
        assert any("exceeds daily cap" in e for e in errors)

    def test_unreferenced_creative(self) -> None:
        plan = _make_plan(
            creatives={
                "hero": Creative(
                    image_path="test.png",
                    primary_text="Test",
                    headline="Test",
                    url="https://example.com",
                ),
                "unused": Creative(
                    image_path="test2.png",
                    primary_text="Unused",
                    headline="Unused",
                    url="https://example.com",
                ),
            },
        )
        errors = validate_plan(plan)
        assert any("unused" in e and "never referenced" in e for e in errors)

    def test_bad_account_id(self) -> None:
        plan = _make_plan(account_id="bad_id")
        errors = validate_plan(plan)
        assert any("act_" in e for e in errors)


class TestValidateOrRaise:
    def test_raises_on_errors(self) -> None:
        plan = _make_plan(
            budget_policy=BudgetPolicy(daily_cap=10.0, currency="USD"),
        )
        with pytest.raises(ValidationError, match="validation failed"):
            validate_or_raise(plan)

    def test_no_raise_on_valid(self) -> None:
        plan = _make_plan()
        validate_or_raise(plan)  # Should not raise
