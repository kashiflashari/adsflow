from __future__ import annotations

import logging

from adflow.errors import BudgetPolicyError, redact
from adflow.spec import BudgetPolicy, Plan

logger = logging.getLogger("adflow.budget_policy")


def total_daily_spend(plan: Plan) -> float:
    """Sum of all ad set daily budgets across all campaigns."""
    total = 0.0
    for campaign in plan.campaigns:
        for adset in campaign.adsets:
            total += adset.daily_budget
    return total


def evaluate_caps(policy: BudgetPolicy, plan: Plan) -> list[str]:
    """Evaluate budget caps against the plan. Returns list of violation messages.

    Pure function — no I/O, no side effects.
    """
    violations: list[str] = []
    daily_total = total_daily_spend(plan)

    if policy.daily_cap is not None and daily_total > policy.daily_cap:
        violations.append(
            f"Total daily spend ${daily_total:.2f} exceeds daily cap "
            f"${policy.daily_cap:.2f} ({policy.currency})"
        )

    if policy.lifetime_cap is not None:
        # Lifetime check: if daily spend runs for even 1 day, it must not exceed
        # the lifetime cap. This is a minimum sanity check.
        if daily_total > policy.lifetime_cap:
            violations.append(
                f"Total daily spend ${daily_total:.2f} exceeds lifetime cap "
                f"${policy.lifetime_cap:.2f} ({policy.currency}) — "
                f"budget would be exceeded in less than one day"
            )

    return violations


def check_budget_at_launch(policy: BudgetPolicy, plan: Plan) -> None:
    """Re-check budget policy at launch time. Raises BudgetPolicyError on violation.

    This is called separately from parse-time validation because the plan
    may have been edited between lint and launch (CLAUDE.md §0.6).
    """
    logger.debug("Re-checking budget policy at launch time")
    violations = evaluate_caps(policy, plan)

    if violations:
        msg = "Budget policy violation(s) at launch time:\n" + "\n".join(
            f"  - {v}" for v in violations
        )
        logger.error(redact(msg))
        raise BudgetPolicyError(msg)

    logger.info(
        "Budget policy OK: daily spend $%.2f within caps", total_daily_spend(plan)
    )
