from __future__ import annotations

import json
from pathlib import Path

import pytest

from adflow.spec import (
    Ad,
    AdSet,
    BudgetPolicy,
    Campaign,
    Creative,
    Plan,
    Targeting,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures"
PLANS_DIR = FIXTURES_DIR / "plans"
META_DIR = FIXTURES_DIR / "meta"
CREATIVES_DIR = FIXTURES_DIR / "creatives"


@pytest.fixture
def sample_targeting() -> Targeting:
    return Targeting(
        age_min=25,
        age_max=54,
        geos=["US"],
        interests=["fitness"],
    )


@pytest.fixture
def sample_creative(tmp_path: Path) -> Creative:
    # Create a minimal valid image
    from PIL import Image

    img_path = tmp_path / "test.png"
    img = Image.new("RGB", (1200, 628), color=(255, 0, 0))
    img.save(img_path)

    return Creative(
        type="image",
        image_path=str(img_path),
        primary_text="Test your fitness journey",
        headline="Start Today",
        description="Free trial",
        call_to_action="LEARN_MORE",
        url="https://example.com/landing?utm_source=meta",
    )


@pytest.fixture
def sample_plan(sample_targeting: Targeting, sample_creative: Creative) -> Plan:
    return Plan(
        plan_name="test-plan",
        platform="meta",
        account_id="act_123456789",
        budget_policy=BudgetPolicy(
            daily_cap=500.0,
            lifetime_cap=15000.0,
            currency="USD",
        ),
        campaigns=[
            Campaign(
                name="Test Campaign",
                objective="conversions",
                adsets=[
                    AdSet(
                        name="Test AdSet",
                        daily_budget=50.0,
                        targeting=sample_targeting,
                        ads=[
                            Ad(name="Test Ad", creative_ref="hero"),
                        ],
                    ),
                ],
            ),
        ],
        creatives={"hero": sample_creative},
    )


@pytest.fixture
def clean_plan_path() -> Path:
    return PLANS_DIR / "clean.yml"


@pytest.fixture
def bad_plan_path() -> Path:
    return PLANS_DIR / "bad_budget.yml"
