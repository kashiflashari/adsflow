from __future__ import annotations

import logging
from pathlib import Path

import jinja2
import yaml

from adflow.errors import ValidationError, redact
from adflow.spec import Plan

logger = logging.getLogger("adflow.loader")


def _render_templates(raw: dict, context: dict[str, str] | None = None) -> dict:
    """Recursively render Jinja2 templates in string values."""
    if context is None:
        context = {}
    env = jinja2.Environment(undefined=jinja2.StrictUndefined)

    def _render(value: object) -> object:
        if isinstance(value, str) and "{{" in value:
            try:
                template = env.from_string(value)
                return template.render(context)
            except jinja2.UndefinedError:
                # Leave unresolved templates as-is; they'll be resolved at launch
                return value
        if isinstance(value, dict):
            return {k: _render(v) for k, v in value.items()}
        if isinstance(value, list):
            return [_render(item) for item in value]
        return value

    return _render(raw)  # type: ignore[return-value]


def _build_template_context(raw: dict) -> dict[str, str]:
    """Build Jinja2 context from plan-level fields."""
    ctx: dict[str, str] = {}
    ctx["platform"] = raw.get("platform", "")
    ctx["plan_name"] = raw.get("plan_name", "")
    # Add campaign names for creative URL templates
    for campaign in raw.get("campaigns", []):
        campaign_name = campaign.get("name", "")
        ctx["campaign_name"] = campaign_name
        break  # Just set the first one as default
    return ctx


def load_plan(path: str | Path) -> Plan:
    """Load and validate a Plan from a YAML file.

    Performs Jinja2 template rendering for UTM parameters in creative URLs.
    This is the only function that does file I/O for plan loading.
    """
    path = Path(path)
    if not path.exists():
        msg = f"Plan file not found: {path}"
        raise ValidationError(msg)

    if not path.suffix.lower() in (".yml", ".yaml"):
        msg = f"Plan file must be .yml or .yaml, got: {path.suffix}"
        raise ValidationError(msg)

    logger.debug("Loading plan from %s", redact(str(path)))

    try:
        raw_text = path.read_text(encoding="utf-8")
    except OSError as exc:
        msg = f"Could not read plan file: {exc}"
        raise ValidationError(msg) from exc

    try:
        raw = yaml.safe_load(raw_text)
    except yaml.YAMLError as exc:
        msg = f"Invalid YAML: {exc}"
        raise ValidationError(msg) from exc

    if not isinstance(raw, dict):
        msg = "Plan YAML must be a mapping at the top level"
        raise ValidationError(msg)

    # Resolve image paths relative to the plan file
    plan_dir = path.parent
    if "creatives" in raw:
        for _name, creative in raw["creatives"].items():
            if isinstance(creative, dict) and "image_path" in creative:
                img_path = Path(creative["image_path"])
                if not img_path.is_absolute():
                    creative["image_path"] = str(plan_dir / img_path)

    # Render Jinja2 templates in creative URLs
    context = _build_template_context(raw)
    raw = _render_templates(raw, context)

    try:
        plan = Plan.model_validate(raw)
    except Exception as exc:
        msg = f"Plan schema validation failed: {exc}"
        raise ValidationError(msg) from exc

    logger.info("Loaded plan %r with %d campaign(s)", plan.plan_name, len(plan.campaigns))
    return plan
