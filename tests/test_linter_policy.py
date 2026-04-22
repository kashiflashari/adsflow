from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from adflow.linter.base import Severity
from adflow.linter.policy import run_policy_lint
from adflow.spec import (
    Ad,
    AdSet,
    BudgetPolicy,
    Campaign,
    Creative,
    Plan,
    Targeting,
)


def _make_plan(primary_text: str = "Test copy", headline: str = "Test") -> Plan:
    return Plan(
        plan_name="test",
        platform="meta",
        account_id="act_123",
        budget_policy=BudgetPolicy(daily_cap=500.0, currency="USD"),
        campaigns=[
            Campaign(
                name="C1",
                adsets=[
                    AdSet(
                        name="AS1",
                        daily_budget=50.0,
                        targeting=Targeting(geos=["US"], interests=["fitness"]),
                        ads=[Ad(name="A1", creative_ref="hero")],
                    ),
                ],
            ),
        ],
        creatives={
            "hero": Creative(
                image_path="test.png",
                primary_text=primary_text,
                headline=headline,
                url="https://example.com?utm_source=meta",
            ),
        },
    )


def _mock_tool_response(findings: list[dict]) -> MagicMock:
    """Create a mock Anthropic response with tool_use blocks."""
    tool_block = MagicMock()
    tool_block.type = "tool_use"
    tool_block.name = "report_findings"
    tool_block.input = {"findings": findings}

    response = MagicMock()
    response.content = [tool_block]
    return response


def _mock_empty_response() -> MagicMock:
    """Create a mock response with no findings."""
    return _mock_tool_response([])


class TestRunPolicyLint:
    @pytest.mark.asyncio
    async def test_clean_copy_no_findings(self) -> None:
        """Clean copy should return no findings."""
        client = AsyncMock()
        client.messages.create = AsyncMock(return_value=_mock_empty_response())

        plan = _make_plan(
            primary_text="Transform your fitness journey",
            headline="Start Today",
        )
        findings = await run_policy_lint(plan, client)
        assert findings == []
        # Verify only one API call was made (one ad = one call)
        assert client.messages.create.call_count == 1

    @pytest.mark.asyncio
    async def test_policy_violation_detected(self) -> None:
        """LLM detects a policy violation in the copy."""
        mock_findings = [
            {
                "rule_code": "META_PERSONAL_ATTRIBUTES",
                "severity": "error",
                "message": "Copy asserts personal attributes about the viewer",
            }
        ]
        client = AsyncMock()
        client.messages.create = AsyncMock(
            return_value=_mock_tool_response(mock_findings)
        )

        plan = _make_plan(
            primary_text="Struggling with your weight?",
            headline="Lose Weight Fast",
        )
        findings = await run_policy_lint(plan, client)
        assert len(findings) == 1
        assert findings[0].rule_code == "META_PERSONAL_ATTRIBUTES"
        assert findings[0].severity == Severity.ERROR

    @pytest.mark.asyncio
    async def test_multiple_ads_multiple_calls(self) -> None:
        """Each ad should get exactly one API call."""
        client = AsyncMock()
        client.messages.create = AsyncMock(return_value=_mock_empty_response())

        plan = Plan(
            plan_name="test",
            platform="meta",
            account_id="act_123",
            budget_policy=BudgetPolicy(daily_cap=500.0, currency="USD"),
            campaigns=[
                Campaign(
                    name="C1",
                    adsets=[
                        AdSet(
                            name="AS1",
                            daily_budget=50.0,
                            targeting=Targeting(geos=["US"]),
                            ads=[
                                Ad(name="A1", creative_ref="hero"),
                                Ad(name="A2", creative_ref="hero"),
                            ],
                        ),
                    ],
                ),
            ],
            creatives={
                "hero": Creative(
                    image_path="test.png",
                    primary_text="Test",
                    headline="Test",
                    url="https://example.com",
                ),
            },
        )

        await run_policy_lint(plan, client)
        assert client.messages.create.call_count == 2

    @pytest.mark.asyncio
    async def test_skips_missing_creative(self) -> None:
        """If creative_ref doesn't exist, skip the ad (validator catches this)."""
        client = AsyncMock()
        client.messages.create = AsyncMock(return_value=_mock_empty_response())

        plan = Plan(
            plan_name="test",
            platform="meta",
            account_id="act_123",
            budget_policy=BudgetPolicy(daily_cap=500.0, currency="USD"),
            campaigns=[
                Campaign(
                    name="C1",
                    adsets=[
                        AdSet(
                            name="AS1",
                            daily_budget=50.0,
                            targeting=Targeting(geos=["US"]),
                            ads=[Ad(name="A1", creative_ref="missing")],
                        ),
                    ],
                ),
            ],
            creatives={},
        )

        findings = await run_policy_lint(plan, client)
        assert findings == []
        assert client.messages.create.call_count == 0

    @pytest.mark.asyncio
    async def test_api_error_raises_lint_error(self) -> None:
        """API errors should propagate as LintError."""
        from adflow.errors import LintError

        client = AsyncMock()
        client.messages.create = AsyncMock(side_effect=Exception("API error"))

        plan = _make_plan()
        with pytest.raises(LintError, match="Policy lint failed"):
            await run_policy_lint(plan, client)
