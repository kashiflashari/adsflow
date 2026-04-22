from __future__ import annotations

from pathlib import Path

import pytest

from adflow.linter.base import Severity
from adflow.linter.static import (
    check_budget_policy,
    check_call_to_action,
    check_creative_text_lengths,
    check_creative_urls,
    check_image_files,
    check_targeting,
    run_static_lint,
)
from adflow.spec import (
    Ad,
    AdSet,
    BudgetPolicy,
    Campaign,
    Creative,
    Plan,
    Targeting,
)


def _make_plan(creatives: dict[str, Creative] | None = None, **overrides: object) -> Plan:
    defaults: dict[str, object] = {
        "plan_name": "test",
        "platform": "meta",
        "account_id": "act_123",
        "budget_policy": BudgetPolicy(daily_cap=500.0, currency="USD"),
        "campaigns": [
            Campaign(
                name="C1",
                adsets=[
                    AdSet(
                        name="AS1",
                        daily_budget=50.0,
                        targeting=Targeting(
                            age_min=25, age_max=54, geos=["US"], interests=["fitness"]
                        ),
                        ads=[Ad(name="A1", creative_ref="hero")],
                    ),
                ],
            ),
        ],
        "creatives": creatives or {
            "hero": Creative(
                image_path="nonexistent.png",
                primary_text="Test",
                headline="Test",
                url="https://example.com?utm_source=meta",
            ),
        },
    }
    defaults.update(overrides)
    return Plan(**defaults)  # type: ignore[arg-type]


class TestCheckCreativeUrls:
    def test_valid_url(self) -> None:
        plan = _make_plan(creatives={
            "hero": Creative(
                image_path="test.png",
                primary_text="Test",
                headline="Test",
                url="https://example.com?utm_source=meta",
            )
        })
        findings = check_creative_urls(plan)
        assert all(f.severity != Severity.ERROR for f in findings)

    def test_missing_scheme(self) -> None:
        plan = _make_plan(creatives={
            "hero": Creative(
                image_path="test.png",
                primary_text="Test",
                headline="Test",
                url="example.com/page",
            )
        })
        findings = check_creative_urls(plan)
        error_codes = [f.rule_code for f in findings if f.severity == Severity.ERROR]
        assert "URL_NO_SCHEME" in error_codes

    def test_missing_utm(self) -> None:
        plan = _make_plan(creatives={
            "hero": Creative(
                image_path="test.png",
                primary_text="Test",
                headline="Test",
                url="https://example.com/page",
            )
        })
        findings = check_creative_urls(plan)
        warning_codes = [f.rule_code for f in findings if f.severity == Severity.WARNING]
        assert "URL_MISSING_UTM" in warning_codes


class TestCheckCreativeTextLengths:
    def test_within_limits(self) -> None:
        plan = _make_plan(creatives={
            "hero": Creative(
                image_path="test.png",
                primary_text="Short text",
                headline="Short",
                url="https://example.com?utm_source=meta",
            )
        })
        findings = check_creative_text_lengths(plan)
        assert len(findings) == 0

    def test_primary_text_too_long(self) -> None:
        plan = _make_plan(creatives={
            "hero": Creative(
                image_path="test.png",
                primary_text="A" * 200,
                headline="Short",
                url="https://example.com?utm_source=meta",
            )
        })
        findings = check_creative_text_lengths(plan)
        assert any(f.rule_code == "TEXT_PRIMARY_TOO_LONG" for f in findings)

    def test_headline_too_long(self) -> None:
        plan = _make_plan(creatives={
            "hero": Creative(
                image_path="test.png",
                primary_text="Short",
                headline="A" * 50,
                url="https://example.com?utm_source=meta",
            )
        })
        findings = check_creative_text_lengths(plan)
        assert any(f.rule_code == "TEXT_HEADLINE_TOO_LONG" for f in findings)


class TestCheckImageFiles:
    def test_image_not_found(self) -> None:
        plan = _make_plan()
        findings = check_image_files(plan)
        assert any(f.rule_code == "IMAGE_NOT_FOUND" for f in findings)

    def test_image_too_small(self, tmp_path: Path) -> None:
        from PIL import Image

        small_img = tmp_path / "small.png"
        Image.new("RGB", (100, 100)).save(small_img)

        plan = _make_plan(creatives={
            "hero": Creative(
                image_path=str(small_img),
                primary_text="Test",
                headline="Test",
                url="https://example.com?utm_source=meta",
            )
        })
        findings = check_image_files(plan)
        assert any(f.rule_code == "IMAGE_TOO_SMALL" for f in findings)

    def test_valid_image(self, tmp_path: Path) -> None:
        from PIL import Image

        valid_img = tmp_path / "valid.png"
        Image.new("RGB", (1200, 628)).save(valid_img)

        plan = _make_plan(creatives={
            "hero": Creative(
                image_path=str(valid_img),
                primary_text="Test",
                headline="Test",
                url="https://example.com?utm_source=meta",
            )
        })
        findings = check_image_files(plan)
        assert not any(
            f.rule_code in ("IMAGE_NOT_FOUND", "IMAGE_TOO_SMALL", "IMAGE_BAD_FORMAT")
            for f in findings
        )


class TestCheckTargeting:
    def test_broad_targeting_warning(self) -> None:
        plan = _make_plan(
            campaigns=[
                Campaign(
                    name="C1",
                    adsets=[
                        AdSet(
                            name="AS1",
                            daily_budget=50.0,
                            targeting=Targeting(
                                age_min=18, age_max=65, geos=["US"], interests=[]
                            ),
                            ads=[Ad(name="A1", creative_ref="hero")],
                        ),
                    ],
                ),
            ],
        )
        findings = check_targeting(plan)
        assert any(f.rule_code == "TARGETING_TOO_BROAD" for f in findings)

    def test_bad_geo_code(self) -> None:
        plan = _make_plan(
            campaigns=[
                Campaign(
                    name="C1",
                    adsets=[
                        AdSet(
                            name="AS1",
                            daily_budget=50.0,
                            targeting=Targeting(
                                geos=["USA"],  # Should be 2-letter
                                interests=["fitness"],
                            ),
                            ads=[Ad(name="A1", creative_ref="hero")],
                        ),
                    ],
                ),
            ],
        )
        findings = check_targeting(plan)
        assert any(f.rule_code == "TARGETING_BAD_GEO" for f in findings)


class TestCheckCallToAction:
    def test_valid_cta(self) -> None:
        plan = _make_plan()
        findings = check_call_to_action(plan)
        assert len(findings) == 0

    def test_invalid_cta(self) -> None:
        plan = _make_plan(creatives={
            "hero": Creative(
                image_path="test.png",
                primary_text="Test",
                headline="Test",
                url="https://example.com?utm_source=meta",
                call_to_action="INVALID_CTA",
            )
        })
        findings = check_call_to_action(plan)
        assert any(f.rule_code == "CREATIVE_BAD_CTA" for f in findings)


class TestRunStaticLint:
    def test_returns_list(self) -> None:
        plan = _make_plan()
        findings = run_static_lint(plan)
        assert isinstance(findings, list)
