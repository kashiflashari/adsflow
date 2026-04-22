from __future__ import annotations

import logging
import re
from pathlib import Path
from urllib.parse import urlparse

from adflow.budget_policy import evaluate_caps, total_daily_spend
from adflow.errors import redact
from adflow.linter.base import LintFinding, Severity
from adflow.spec import Plan

logger = logging.getLogger("adflow.linter.static")

# Character limits (Meta best practices)
PRIMARY_TEXT_MAX = 125
HEADLINE_MAX = 40
DESCRIPTION_MAX = 30

# Image dimension requirements (Meta single image)
MIN_IMAGE_WIDTH = 600
MIN_IMAGE_HEIGHT = 600
RECOMMENDED_WIDTH = 1200
RECOMMENDED_HEIGHT = 628


def check_creative_urls(plan: Plan) -> list[LintFinding]:
    """Validate creative destination URLs."""
    findings: list[LintFinding] = []

    for name, creative in plan.creatives.items():
        path = f"creatives.{name}.url"

        parsed = urlparse(creative.url)
        if not parsed.scheme:
            findings.append(
                LintFinding(
                    rule_code="URL_NO_SCHEME",
                    severity=Severity.ERROR,
                    message=f"URL missing scheme (http/https): {creative.url!r}",
                    path=path,
                )
            )
        elif parsed.scheme not in ("http", "https"):
            findings.append(
                LintFinding(
                    rule_code="URL_BAD_SCHEME",
                    severity=Severity.ERROR,
                    message=f"URL has unsupported scheme {parsed.scheme!r}",
                    path=path,
                )
            )

        if parsed.scheme and not parsed.netloc:
            findings.append(
                LintFinding(
                    rule_code="URL_NO_HOST",
                    severity=Severity.ERROR,
                    message=f"URL missing host: {creative.url!r}",
                    path=path,
                )
            )

        # Warn if no UTM parameters
        if "utm_source" not in creative.url:
            findings.append(
                LintFinding(
                    rule_code="URL_MISSING_UTM",
                    severity=Severity.WARNING,
                    message="URL missing utm_source parameter",
                    path=path,
                )
            )

    return findings


def check_creative_text_lengths(plan: Plan) -> list[LintFinding]:
    """Check creative text against recommended character limits."""
    findings: list[LintFinding] = []

    for name, creative in plan.creatives.items():
        if len(creative.primary_text) > PRIMARY_TEXT_MAX:
            findings.append(
                LintFinding(
                    rule_code="TEXT_PRIMARY_TOO_LONG",
                    severity=Severity.WARNING,
                    message=(
                        f"Primary text is {len(creative.primary_text)} chars, "
                        f"recommended max is {PRIMARY_TEXT_MAX}"
                    ),
                    path=f"creatives.{name}.primary_text",
                )
            )

        if len(creative.headline) > HEADLINE_MAX:
            findings.append(
                LintFinding(
                    rule_code="TEXT_HEADLINE_TOO_LONG",
                    severity=Severity.WARNING,
                    message=(
                        f"Headline is {len(creative.headline)} chars, "
                        f"recommended max is {HEADLINE_MAX}"
                    ),
                    path=f"creatives.{name}.headline",
                )
            )

        if creative.description and len(creative.description) > DESCRIPTION_MAX:
            findings.append(
                LintFinding(
                    rule_code="TEXT_DESCRIPTION_TOO_LONG",
                    severity=Severity.WARNING,
                    message=(
                        f"Description is {len(creative.description)} chars, "
                        f"recommended max is {DESCRIPTION_MAX}"
                    ),
                    path=f"creatives.{name}.description",
                )
            )

    return findings


def check_image_files(plan: Plan) -> list[LintFinding]:
    """Check that creative image files exist and meet dimension requirements."""
    findings: list[LintFinding] = []

    for name, creative in plan.creatives.items():
        path = f"creatives.{name}.image_path"
        img_path = Path(creative.image_path)

        if not img_path.exists():
            findings.append(
                LintFinding(
                    rule_code="IMAGE_NOT_FOUND",
                    severity=Severity.ERROR,
                    message=f"Image file not found: {creative.image_path}",
                    path=path,
                )
            )
            continue

        if not img_path.suffix.lower() in (".png", ".jpg", ".jpeg"):
            findings.append(
                LintFinding(
                    rule_code="IMAGE_BAD_FORMAT",
                    severity=Severity.ERROR,
                    message=f"Unsupported image format: {img_path.suffix}",
                    path=path,
                )
            )
            continue

        # Check dimensions with Pillow
        try:
            from PIL import Image

            with Image.open(img_path) as img:
                width, height = img.size

            if width < MIN_IMAGE_WIDTH or height < MIN_IMAGE_HEIGHT:
                findings.append(
                    LintFinding(
                        rule_code="IMAGE_TOO_SMALL",
                        severity=Severity.ERROR,
                        message=(
                            f"Image is {width}x{height}, minimum is "
                            f"{MIN_IMAGE_WIDTH}x{MIN_IMAGE_HEIGHT}"
                        ),
                        path=path,
                    )
                )
            elif width < RECOMMENDED_WIDTH or height < RECOMMENDED_HEIGHT:
                findings.append(
                    LintFinding(
                        rule_code="IMAGE_BELOW_RECOMMENDED",
                        severity=Severity.INFO,
                        message=(
                            f"Image is {width}x{height}, recommended is "
                            f"{RECOMMENDED_WIDTH}x{RECOMMENDED_HEIGHT}"
                        ),
                        path=path,
                    )
                )

        except Exception as exc:
            findings.append(
                LintFinding(
                    rule_code="IMAGE_UNREADABLE",
                    severity=Severity.ERROR,
                    message=f"Could not read image: {exc}",
                    path=path,
                )
            )

    return findings


def check_budget_policy(plan: Plan) -> list[LintFinding]:
    """Lint budget policy for issues."""
    findings: list[LintFinding] = []
    violations = evaluate_caps(plan.budget_policy, plan)

    for v in violations:
        findings.append(
            LintFinding(
                rule_code="BUDGET_CAP_EXCEEDED",
                severity=Severity.ERROR,
                message=v,
                path="budget_policy",
            )
        )

    # Warn on very small daily budgets
    for campaign in plan.campaigns:
        for adset in campaign.adsets:
            if adset.daily_budget < 1.0:
                findings.append(
                    LintFinding(
                        rule_code="BUDGET_TOO_LOW",
                        severity=Severity.WARNING,
                        message=(
                            f"Daily budget ${adset.daily_budget:.2f} is very low — "
                            f"may not deliver"
                        ),
                        path=f"campaigns.{campaign.name}.adsets.{adset.name}.daily_budget",
                    )
                )

    return findings


def check_targeting(plan: Plan) -> list[LintFinding]:
    """Lint targeting configuration."""
    findings: list[LintFinding] = []

    for campaign in plan.campaigns:
        for adset in campaign.adsets:
            t = adset.targeting
            base_path = f"campaigns.{campaign.name}.adsets.{adset.name}.targeting"

            # Very broad targeting warning
            if t.age_min <= 18 and t.age_max >= 65 and not t.interests:
                findings.append(
                    LintFinding(
                        rule_code="TARGETING_TOO_BROAD",
                        severity=Severity.WARNING,
                        message="Targeting is very broad (all ages, no interests)",
                        path=base_path,
                    )
                )

            # Narrow age range info
            if t.age_max - t.age_min < 5:
                findings.append(
                    LintFinding(
                        rule_code="TARGETING_NARROW_AGE",
                        severity=Severity.INFO,
                        message=f"Very narrow age range: {t.age_min}-{t.age_max}",
                        path=base_path,
                    )
                )

            # Check geo codes are 2-letter
            for geo in t.geos:
                if not re.match(r"^[A-Z]{2}$", geo):
                    findings.append(
                        LintFinding(
                            rule_code="TARGETING_BAD_GEO",
                            severity=Severity.ERROR,
                            message=f"Invalid geo code: {geo!r} (expected 2-letter ISO)",
                            path=f"{base_path}.geos",
                        )
                    )

    return findings


def check_call_to_action(plan: Plan) -> list[LintFinding]:
    """Validate call-to-action values."""
    findings: list[LintFinding] = []
    valid_ctas = {
        "LEARN_MORE",
        "SHOP_NOW",
        "SIGN_UP",
        "SUBSCRIBE",
        "DOWNLOAD",
        "GET_OFFER",
        "BOOK_TRAVEL",
        "CONTACT_US",
        "APPLY_NOW",
        "GET_QUOTE",
        "WATCH_MORE",
        "SEND_MESSAGE",
        "ORDER_NOW",
        "BUY_NOW",
        "NO_BUTTON",
    }

    for name, creative in plan.creatives.items():
        if creative.call_to_action not in valid_ctas:
            findings.append(
                LintFinding(
                    rule_code="CREATIVE_BAD_CTA",
                    severity=Severity.ERROR,
                    message=(
                        f"Invalid call_to_action: {creative.call_to_action!r}. "
                        f"Must be one of: {', '.join(sorted(valid_ctas))}"
                    ),
                    path=f"creatives.{name}.call_to_action",
                )
            )

    return findings


def run_static_lint(plan: Plan) -> list[LintFinding]:
    """Run all deterministic lint rules. Pure, no network, no LLM."""
    logger.info("Running static lint on plan %r", plan.plan_name)

    findings: list[LintFinding] = []
    findings.extend(check_creative_urls(plan))
    findings.extend(check_creative_text_lengths(plan))
    findings.extend(check_image_files(plan))
    findings.extend(check_budget_policy(plan))
    findings.extend(check_targeting(plan))
    findings.extend(check_call_to_action(plan))

    logger.info("Static lint complete: %d finding(s)", len(findings))
    return findings
