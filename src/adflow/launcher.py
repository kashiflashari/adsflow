from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from adflow.budget_policy import check_budget_at_launch
from adflow.errors import LaunchError, LintError, redact
from adflow.linter.base import LintFinding, Severity, has_blocking_errors
from adflow.linter.static import run_static_lint
from adflow.loader import load_plan
from adflow.manifest import compute_plan_hash, write_manifest
from adflow.platforms.base import AbstractAdapter, CreatedEntity, EntityType
from adflow.spec import Plan
from adflow.validator import validate_or_raise, validate_plan

logger = logging.getLogger("adflow.launcher")


@dataclass
class LaunchResult:
    """Result of a launch operation."""

    success: bool
    manifest_path: str = ""
    entities: list[CreatedEntity] = field(default_factory=list)
    dry_run: bool = False
    plan_hash: str = ""
    summary: str = ""
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


@dataclass
class DryRunResult:
    """Result of a dry-run showing what would be created."""

    plan_name: str
    plan_hash: str
    platform: str
    account_id: str
    campaigns: list[dict[str, Any]] = field(default_factory=list)
    total_daily_spend: float = 0.0
    total_entities: int = 0
    lint_findings: list[LintFinding] = field(default_factory=list)
    summary: str = ""
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _build_targeting_dict(targeting: Any) -> dict:
    """Convert targeting spec to Meta API format."""
    t: dict[str, Any] = {}

    # Age targeting
    t["age_min"] = targeting.age_min
    t["age_max"] = targeting.age_max

    # Geo targeting
    if targeting.geos:
        t["geo_locations"] = {
            "countries": targeting.geos,
        }

    # Interest targeting
    if targeting.interests:
        t["interests"] = [{"name": i} for i in targeting.interests]

    # Custom audiences
    if targeting.custom_audiences:
        t["custom_audiences"] = [{"id": ca} for ca in targeting.custom_audiences]

    if targeting.excluded_custom_audiences:
        t["excluded_custom_audiences"] = [
            {"id": ca} for ca in targeting.excluded_custom_audiences
        ]

    return t


async def dry_run(
    plan_path: str | Path,
    *,
    allow_warnings: bool = False,
    skip_policy_lint: bool = False,
) -> DryRunResult:
    """Dry-run: validate, lint, and show what would be created without hitting APIs."""
    plan = load_plan(plan_path)

    # Validate — in dry-run mode, collect errors instead of raising
    validation_errors = validate_plan(plan)

    result = DryRunResult(
        plan_name=plan.plan_name,
        plan_hash=compute_plan_hash(plan),
        platform=plan.platform,
        account_id=plan.account_id,
    )

    if validation_errors:
        result.errors = validation_errors
        result.summary = f"Validation failed with {len(validation_errors)} error(s)"
        return result

    # Run static lint
    findings = run_static_lint(plan)

    # Optionally run policy lint
    if not skip_policy_lint:
        try:
            import anthropic

            client = anthropic.AsyncAnthropic()
            from adflow.linter.policy import run_policy_lint

            policy_findings = await run_policy_lint(plan, client)
            findings.extend(policy_findings)
        except Exception as exc:
            logger.warning("Policy lint skipped: %s", redact(str(exc)))

    # Check for blocking findings
    result.lint_findings = findings
    errors = [f for f in findings if f.severity == Severity.ERROR]
    warnings = [f for f in findings if f.severity == Severity.WARNING]

    if errors:
        result.errors = [f.format_short() for f in errors]
    if warnings:
        result.warnings = [f.format_short() for f in warnings]

    if has_blocking_errors(findings, allow_warnings=allow_warnings):
        result.summary = f"Dry run blocked: {len(errors)} error(s), {len(warnings)} warning(s)"
        return result

    # Build the dry-run preview
    total_entities = 0
    total_daily = 0.0

    for campaign in plan.campaigns:
        campaign_info: dict[str, Any] = {
            "name": campaign.name,
            "objective": campaign.objective,
            "adsets": [],
        }
        total_entities += 1  # campaign

        for adset in campaign.adsets:
            adset_info: dict[str, Any] = {
                "name": adset.name,
                "daily_budget": adset.daily_budget,
                "targeting": {
                    "ages": f"{adset.targeting.age_min}-{adset.targeting.age_max}",
                    "geos": adset.targeting.geos,
                    "interests": adset.targeting.interests,
                },
                "ads": [ad.name for ad in adset.ads],
            }
            total_entities += 1  # adset
            total_entities += len(adset.ads)  # ads
            total_daily += adset.daily_budget
            campaign_info["adsets"].append(adset_info)

        result.campaigns.append(campaign_info)

    # Count unique images to upload
    image_count = len(plan.creatives)
    total_entities += image_count

    result.total_daily_spend = total_daily
    result.total_entities = total_entities
    result.summary = (
        f"Would create {total_entities} entities "
        f"(${total_daily:.2f}/day) across {len(plan.campaigns)} campaign(s)"
    )

    return result


async def launch(
    plan_path: str | Path,
    adapter: AbstractAdapter,
    *,
    allow_warnings: bool = False,
    skip_policy_lint: bool = False,
    launches_dir: str | Path = "launches",
) -> LaunchResult:
    """Full launch pipeline: load → validate → lint → budget recheck → create → manifest.

    This is the real deal. Only called when --launch / confirm_token is provided.
    All entities are created with status=PAUSED (CLAUDE.md §0.1).
    """
    result = LaunchResult(success=False)

    # Step 1: Load and validate
    plan = load_plan(plan_path)
    validate_or_raise(plan)
    result.plan_hash = compute_plan_hash(plan)

    # Step 2: Static lint
    findings = run_static_lint(plan)

    # Step 3: Policy lint (optional)
    if not skip_policy_lint:
        try:
            import anthropic

            client = anthropic.AsyncAnthropic()
            from adflow.linter.policy import run_policy_lint

            policy_findings = await run_policy_lint(plan, client)
            findings.extend(policy_findings)
        except Exception as exc:
            logger.warning("Policy lint skipped during launch: %s", redact(str(exc)))

    # Step 4: Check for blocking findings (CLAUDE.md §0.5)
    errors = [f for f in findings if f.severity == Severity.ERROR]
    warnings = [f for f in findings if f.severity == Severity.WARNING]

    if errors:
        result.errors = [f.format_short() for f in errors]

    if warnings:
        result.warnings = [f.format_short() for f in warnings]

    if has_blocking_errors(findings, allow_warnings=allow_warnings):
        msg = f"Launch blocked by lint: {len(errors)} error(s), {len(warnings)} warning(s)"
        result.summary = msg
        raise LintError(msg)

    # Step 5: Budget policy re-check at launch time (CLAUDE.md §0.6)
    check_budget_at_launch(plan.budget_policy, plan)

    # Step 6: Upload creatives
    logger.info("Uploading %d creative(s)...", len(plan.creatives))
    image_hashes: dict[str, str] = {}

    for creative_name, creative in plan.creatives.items():
        image_hash = await adapter.upload_image(
            account_id=plan.account_id,
            image_path=creative.image_path,
            image_name=creative_name,
        )
        image_hashes[creative_name] = image_hash
        result.entities.append(
            CreatedEntity(
                entity_type=EntityType.IMAGE,
                platform_id=image_hash,
                name=creative_name,
            )
        )

    # Step 7: Create campaigns, adsets, ads
    for campaign in plan.campaigns:
        campaign_entity = await adapter.create_campaign(
            account_id=plan.account_id,
            name=campaign.name,
            objective=campaign.objective,
        )
        result.entities.append(campaign_entity)

        for adset in campaign.adsets:
            targeting_dict = _build_targeting_dict(adset.targeting)

            # Daily budget in cents for Meta API
            daily_budget_cents = int(adset.daily_budget * 100)

            adset_entity = await adapter.create_adset(
                account_id=plan.account_id,
                campaign_id=campaign_entity.platform_id,
                name=adset.name,
                daily_budget=daily_budget_cents,
                targeting=targeting_dict,
                billing_event=adset.billing_event,
                optimization_goal=adset.optimization_goal,
                bid_strategy=adset.bid_strategy,
            )
            result.entities.append(adset_entity)

            for ad in adset.ads:
                creative = plan.creatives[ad.creative_ref]
                image_hash = image_hashes[ad.creative_ref]

                creative_spec = {
                    "creative_id": None,  # Will be set by the ad creation
                    "object_story_spec": {
                        "page_id": plan.platform_overrides.get("page_id", ""),
                        "link_data": {
                            "image_hash": image_hash,
                            "link": creative.url,
                            "message": creative.primary_text,
                            "name": creative.headline,
                            "description": creative.description,
                            "call_to_action": {
                                "type": creative.call_to_action,
                                "value": {"link": creative.url},
                            },
                        },
                    },
                }

                ad_entity = await adapter.create_ad(
                    account_id=plan.account_id,
                    adset_id=adset_entity.platform_id,
                    name=ad.name,
                    creative_spec=creative_spec,
                )
                result.entities.append(ad_entity)

    # Step 8: Write manifest BEFORE returning success (CLAUDE.md §0.3)
    manifest_path = write_manifest(
        plan=plan,
        entities=result.entities,
        launches_dir=launches_dir,
    )

    result.success = True
    result.manifest_path = str(manifest_path)
    result.summary = (
        f"Launched {len(result.entities)} entities (all PAUSED). "
        f"Manifest: {manifest_path}"
    )

    logger.info(result.summary)
    return result
