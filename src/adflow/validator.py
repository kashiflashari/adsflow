from __future__ import annotations

import logging

from adflow.budget_policy import evaluate_caps
from adflow.errors import ValidationError, redact
from adflow.spec import Plan

logger = logging.getLogger("adflow.validator")


def validate_plan(plan: Plan) -> list[str]:
    """Run cross-reference and semantic checks on a parsed Plan.

    Returns a list of error messages. Empty list means valid.
    This is NOT the static linter — see linter/static.py for that.
    """
    errors: list[str] = []

    # 1. All creative_ref values must exist in plan.creatives
    for campaign in plan.campaigns:
        for adset in campaign.adsets:
            for ad in adset.ads:
                if ad.creative_ref not in plan.creatives:
                    errors.append(
                        f"Ad {ad.name!r} references creative {ad.creative_ref!r} "
                        f"which is not defined in plan.creatives"
                    )

    # 2. Campaign names must be unique
    campaign_names = [c.name for c in plan.campaigns]
    seen_campaigns: set[str] = set()
    for name in campaign_names:
        if name in seen_campaigns:
            errors.append(f"Duplicate campaign name: {name!r}")
        seen_campaigns.add(name)

    # 3. Ad set names must be unique within each campaign
    for campaign in plan.campaigns:
        adset_names: set[str] = set()
        for adset in campaign.adsets:
            if adset.name in adset_names:
                errors.append(
                    f"Duplicate adset name {adset.name!r} in campaign {campaign.name!r}"
                )
            adset_names.add(adset.name)

    # 4. Ad names must be unique within each ad set
    for campaign in plan.campaigns:
        for adset in campaign.adsets:
            ad_names: set[str] = set()
            for ad in adset.ads:
                if ad.name in ad_names:
                    errors.append(
                        f"Duplicate ad name {ad.name!r} in adset {adset.name!r}"
                    )
                ad_names.add(ad.name)

    # 5. Targeting validation
    for campaign in plan.campaigns:
        for adset in campaign.adsets:
            t = adset.targeting
            if t.age_min > t.age_max:
                errors.append(
                    f"Adset {adset.name!r}: age_min ({t.age_min}) > age_max ({t.age_max})"
                )

    # 6. Budget policy checks
    budget_violations = evaluate_caps(plan.budget_policy, plan)
    errors.extend(budget_violations)

    # 7. Check that all creatives are referenced by at least one ad (warning-level, but we include it)
    referenced_creatives = set()
    for campaign in plan.campaigns:
        for adset in campaign.adsets:
            for ad in adset.ads:
                referenced_creatives.add(ad.creative_ref)

    unreferenced = set(plan.creatives.keys()) - referenced_creatives
    if unreferenced:
        for name in sorted(unreferenced):
            errors.append(f"Creative {name!r} is defined but never referenced by any ad")

    # 8. Account ID format check
    if not plan.account_id.startswith("act_"):
        errors.append(
            f"account_id {plan.account_id!r} should start with 'act_' for Meta platform"
        )

    if errors:
        logger.warning("Validation found %d error(s)", len(errors))
        for err in errors:
            logger.debug("  - %s", redact(err))

    return errors


def validate_or_raise(plan: Plan) -> None:
    """Validate and raise ValidationError if any errors found."""
    errors = validate_plan(plan)
    if errors:
        msg = f"Plan validation failed with {len(errors)} error(s):\n" + "\n".join(
            f"  - {e}" for e in errors
        )
        raise ValidationError(msg)
