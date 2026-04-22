from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING

from adflow.errors import LintError, redact
from adflow.linter.base import LintFinding, Severity
from adflow.linter.prompts import (
    POLICY_LINT_SYSTEM_PROMPT,
    POLICY_LINT_TOOL_SCHEMA,
)
from adflow.spec import Plan

if TYPE_CHECKING:
    import anthropic

logger = logging.getLogger("adflow.linter.policy")

_SEVERITY_MAP = {
    "error": Severity.ERROR,
    "warning": Severity.WARNING,
    "info": Severity.INFO,
}


def _build_ad_review_message(
    ad_name: str,
    primary_text: str,
    headline: str,
    description: str,
    call_to_action: str,
) -> str:
    """Build the user message for reviewing a single ad."""
    return (
        f"Review this ad for policy compliance:\n\n"
        f"Ad name: {ad_name}\n"
        f"Primary text: {primary_text}\n"
        f"Headline: {headline}\n"
        f"Description: {description}\n"
        f"Call to action: {call_to_action}\n\n"
        f"Use the report_findings tool to return your analysis."
    )


def _parse_tool_response(
    response: object,
    ad_path: str,
) -> list[LintFinding]:
    """Parse the Anthropic tool-use response into LintFindings."""
    findings: list[LintFinding] = []

    # Navigate the response to find tool_use blocks
    for block in response.content:  # type: ignore[attr-defined]
        if block.type == "tool_use" and block.name == "report_findings":
            raw_findings = block.input.get("findings", [])
            for raw in raw_findings:
                severity = _SEVERITY_MAP.get(raw.get("severity", ""), Severity.WARNING)
                findings.append(
                    LintFinding(
                        rule_code=raw.get("rule_code", "UNKNOWN"),
                        severity=severity,
                        message=raw.get("message", ""),
                        path=ad_path,
                    )
                )
    return findings


async def _review_single_ad(
    client: anthropic.AsyncAnthropic,
    ad_name: str,
    primary_text: str,
    headline: str,
    description: str,
    call_to_action: str,
    ad_path: str,
) -> list[LintFinding]:
    """Review a single ad via the LLM. One API call per ad — cost discipline."""
    user_message = _build_ad_review_message(
        ad_name, primary_text, headline, description, call_to_action
    )

    try:
        response = await client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=1024,
            system=POLICY_LINT_SYSTEM_PROMPT,
            tools=[POLICY_LINT_TOOL_SCHEMA],  # type: ignore[list-item]
            messages=[{"role": "user", "content": user_message}],
        )
    except Exception as exc:
        logger.error("Policy lint API call failed for ad %r: %s", ad_name, redact(str(exc)))
        raise LintError(f"Policy lint failed for ad {ad_name!r}: {exc}") from exc

    return _parse_tool_response(response, ad_path)


async def run_policy_lint(
    plan: Plan,
    client: anthropic.AsyncAnthropic,
) -> list[LintFinding]:
    """Run LLM-backed policy lint on all ads in the plan.

    Makes one API call per ad. Cost discipline is a feature — do not batch
    or make additional calls.
    """
    logger.info("Running policy lint on plan %r", plan.plan_name)
    all_findings: list[LintFinding] = []

    for campaign in plan.campaigns:
        for adset in campaign.adsets:
            for ad in adset.ads:
                creative = plan.creatives.get(ad.creative_ref)
                if creative is None:
                    # Validator should catch this; skip here.
                    continue

                ad_path = (
                    f"campaigns.{campaign.name}.adsets.{adset.name}.ads.{ad.name}"
                )
                findings = await _review_single_ad(
                    client=client,
                    ad_name=ad.name,
                    primary_text=creative.primary_text,
                    headline=creative.headline,
                    description=creative.description,
                    call_to_action=creative.call_to_action,
                    ad_path=ad_path,
                )
                all_findings.extend(findings)

    logger.info("Policy lint complete: %d finding(s)", len(all_findings))
    return all_findings
