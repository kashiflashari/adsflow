from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from pathlib import Path
from typing import Any

from fastmcp import FastMCP

from adflow import __version__
from adflow.errors import AdflowError, redact
from adflow.manifest import validate_manifest_path

logger = logging.getLogger("adflow.server")

# Process-lifetime secret for HMAC-signing confirmation tokens
_PROCESS_SECRET = secrets.token_bytes(32)

# Single-use token tracking
_used_tokens: set[str] = set()

# Token expiry: 5 minutes
_TOKEN_EXPIRY_SECONDS = 300

mcp = FastMCP(
    "adflow",
    version=__version__,
    description="Declarative ad-launch engine — validate, lint, dry-run, launch, and rollback ad plans.",
)


def _make_result(
    summary: str,
    warnings: list[str] | None = None,
    errors: list[str] | None = None,
    **extra: Any,
) -> dict[str, Any]:
    """Build a standard MCP tool result (CLAUDE.md §5 MCP)."""
    result: dict[str, Any] = {
        "summary": summary,
        "warnings": warnings or [],
        "errors": errors or [],
    }
    result.update(extra)
    return result


def _generate_confirm_token(plan_hash: str, action: str) -> str:
    """Generate an HMAC-signed confirmation token.

    Payload encodes: plan_hash + action + expiry timestamp.
    Token is base64-encoded HMAC signature of the payload.
    """
    expiry = int(time.time()) + _TOKEN_EXPIRY_SECONDS
    payload = json.dumps(
        {"plan_hash": plan_hash, "action": action, "expiry": expiry},
        sort_keys=True,
    )
    signature = hmac.new(_PROCESS_SECRET, payload.encode(), hashlib.sha256).hexdigest()
    # Token = payload:signature (both needed for verification)
    token = f"{payload}:{signature}"
    return token


def _verify_confirm_token(token: str, expected_plan_hash: str, expected_action: str) -> bool:
    """Verify a confirmation token. Returns True if valid and unused."""
    # Check single-use
    if token in _used_tokens:
        return False

    try:
        payload_str, signature = token.rsplit(":", 1)
    except ValueError:
        return False

    # Verify HMAC
    expected_sig = hmac.new(
        _PROCESS_SECRET, payload_str.encode(), hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(signature, expected_sig):
        return False

    # Parse and verify payload
    try:
        payload = json.loads(payload_str)
    except json.JSONDecodeError:
        return False

    if payload.get("plan_hash") != expected_plan_hash:
        return False

    if payload.get("action") != expected_action:
        return False

    if time.time() > payload.get("expiry", 0):
        return False

    # Mark as used (single-use)
    _used_tokens.add(token)
    return True


@mcp.tool()
async def validate_plan(plan_path: str) -> dict[str, Any]:
    """Validate a plan YAML file (schema + cross-references).

    Args:
        plan_path: Path to the plan YAML file.
    """
    try:
        from adflow.loader import load_plan
        from adflow.validator import validate_plan as do_validate

        plan = load_plan(plan_path)
        errors = do_validate(plan)

        if errors:
            return _make_result(
                summary=f"Validation failed with {len(errors)} error(s)",
                errors=errors,
            )

        return _make_result(summary=f"Plan {plan.plan_name!r} is valid")

    except AdflowError as exc:
        return _make_result(summary="Validation failed", errors=[str(exc)])


@mcp.tool()
async def lint_plan(
    plan_path: str,
    skip_policy_lint: bool = False,
    allow_warnings: bool = False,
) -> dict[str, Any]:
    """Lint a plan file (static rules + optional LLM policy check).

    Args:
        plan_path: Path to the plan YAML file.
        skip_policy_lint: If True, skip the LLM-backed policy lint.
        allow_warnings: If True, warnings won't block.
    """
    try:
        from adflow.linter.base import Severity, has_blocking_errors
        from adflow.linter.static import run_static_lint
        from adflow.loader import load_plan
        from adflow.validator import validate_or_raise

        plan = load_plan(plan_path)
        validate_or_raise(plan)

        findings = run_static_lint(plan)

        if not skip_policy_lint:
            try:
                import anthropic

                from adflow.linter.policy import run_policy_lint

                client = anthropic.AsyncAnthropic()
                policy_findings = await run_policy_lint(plan, client)
                findings.extend(policy_findings)
            except Exception as exc:
                logger.warning("Policy lint skipped: %s", redact(str(exc)))

        errors = [f.format_short() for f in findings if f.severity == Severity.ERROR]
        warnings = [f.format_short() for f in findings if f.severity == Severity.WARNING]
        infos = [f.format_short() for f in findings if f.severity == Severity.INFO]

        blocked = has_blocking_errors(findings, allow_warnings=allow_warnings)

        return _make_result(
            summary=(
                f"Lint {'blocked' if blocked else 'passed'}: "
                f"{len(errors)} error(s), {len(warnings)} warning(s), {len(infos)} info(s)"
            ),
            errors=errors,
            warnings=warnings,
            infos=infos,
            blocked=blocked,
        )

    except AdflowError as exc:
        return _make_result(summary="Lint failed", errors=[str(exc)])


@mcp.tool()
async def dry_run(
    plan_path: str,
    skip_policy_lint: bool = False,
    allow_warnings: bool = False,
) -> dict[str, Any]:
    """Dry-run a plan: validate, lint, and preview what would be created.

    Args:
        plan_path: Path to the plan YAML file.
        skip_policy_lint: If True, skip the LLM-backed policy lint.
        allow_warnings: If True, warnings won't block.
    """
    try:
        from adflow.launcher import dry_run as do_dry_run

        result = await do_dry_run(
            plan_path,
            allow_warnings=allow_warnings,
            skip_policy_lint=skip_policy_lint,
        )

        return _make_result(
            summary=result.summary,
            warnings=result.warnings,
            errors=result.errors,
            plan_hash=result.plan_hash,
            campaigns=result.campaigns,
            total_daily_spend=result.total_daily_spend,
            total_entities=result.total_entities,
        )

    except AdflowError as exc:
        return _make_result(summary="Dry run failed", errors=[str(exc)])


@mcp.tool()
async def launch_plan(
    plan_path: str,
    confirm_token: str = "",
    skip_policy_lint: bool = False,
    allow_warnings: bool = False,
) -> dict[str, Any]:
    """Launch a plan to the ad platform (creates PAUSED entities).

    This is a destructive operation. First call without confirm_token to get
    a confirmation token. Second call with the token to execute.

    Args:
        plan_path: Path to the plan YAML file.
        confirm_token: Confirmation token from a previous call. Required to execute.
        skip_policy_lint: If True, skip the LLM-backed policy lint.
        allow_warnings: If True, warnings won't block.
    """
    try:
        from adflow.launcher import dry_run as do_dry_run
        from adflow.manifest import compute_plan_hash
        from adflow.loader import load_plan

        # First pass: compute plan hash for token verification
        plan = load_plan(plan_path)
        plan_hash = compute_plan_hash(plan)

        if not confirm_token:
            # First call: do a dry run and return confirmation token
            result = await do_dry_run(
                plan_path,
                allow_warnings=allow_warnings,
                skip_policy_lint=skip_policy_lint,
            )

            if result.errors:
                return _make_result(
                    summary="Launch blocked by errors",
                    errors=result.errors,
                    warnings=result.warnings,
                )

            token = _generate_confirm_token(plan_hash, "launch")

            return _make_result(
                summary=f"Launch ready: {result.summary}",
                warnings=result.warnings,
                requires_confirmation=True,
                confirm_token=token,
                reason=(
                    f"This will create {result.total_entities} entities "
                    f"on the {result.plan_name!r} plan "
                    f"(${result.total_daily_spend:.2f}/day). "
                    f"Pass the confirm_token to execute."
                ),
                plan_hash=plan_hash,
            )

        # Second call: verify token and launch
        if not _verify_confirm_token(confirm_token, plan_hash, "launch"):
            return _make_result(
                summary="Invalid or expired confirmation token",
                errors=["Confirmation token is invalid, expired, or already used. Request a new one."],
            )

        import httpx

        from adflow.launcher import launch as do_launch
        from adflow.platforms import get_adapter

        token = os.environ.get("META_ACCESS_TOKEN", "")
        if not token:
            return _make_result(
                summary="Launch failed",
                errors=["META_ACCESS_TOKEN not set in environment"],
            )

        async_client = httpx.AsyncClient()
        try:
            adapter = get_adapter("meta", access_token=token, client=async_client)
            result = await do_launch(
                plan_path,
                adapter,
                allow_warnings=allow_warnings,
                skip_policy_lint=skip_policy_lint,
            )

            return _make_result(
                summary=result.summary,
                warnings=result.warnings,
                errors=result.errors,
                manifest_path=result.manifest_path,
                entities_created=len(result.entities),
            )
        finally:
            await async_client.aclose()

    except AdflowError as exc:
        return _make_result(summary="Launch failed", errors=[str(exc)])


@mcp.tool()
async def rollback_launch(
    manifest_path: str,
    confirm_token: str = "",
) -> dict[str, Any]:
    """Roll back a launch by pausing all entities.

    This is a destructive operation requiring confirmation.

    Args:
        manifest_path: Path to the launch manifest.json.
        confirm_token: Confirmation token from a previous call.
    """
    try:
        # Validate path (CLAUDE.md §0.10)
        validated_path = validate_manifest_path(manifest_path)

        from adflow.manifest import read_manifest, compute_plan_hash

        manifest = read_manifest(validated_path)
        plan_hash = manifest.get("plan_hash", "")

        if not confirm_token:
            # First call: return confirmation token
            entity_count = len(manifest.get("entities", []))
            token = _generate_confirm_token(plan_hash, "rollback")

            return _make_result(
                summary=f"Rollback ready for {manifest['plan_name']!r}",
                requires_confirmation=True,
                confirm_token=token,
                reason=(
                    f"This will pause {entity_count} entities from "
                    f"launch {manifest['plan_name']!r}. "
                    f"Pass the confirm_token to execute."
                ),
            )

        # Second call: verify and execute
        if not _verify_confirm_token(confirm_token, plan_hash, "rollback"):
            return _make_result(
                summary="Invalid or expired confirmation token",
                errors=["Confirmation token is invalid, expired, or already used."],
            )

        import httpx

        from adflow.platforms import get_adapter
        from adflow.rollback import rollback as do_rollback

        access_token = os.environ.get("META_ACCESS_TOKEN", "")
        if not access_token:
            return _make_result(
                summary="Rollback failed",
                errors=["META_ACCESS_TOKEN not set in environment"],
            )

        async_client = httpx.AsyncClient()
        try:
            adapter = get_adapter("meta", access_token=access_token, client=async_client)
            result = await do_rollback(validated_path, adapter)
            return result
        finally:
            await async_client.aclose()

    except AdflowError as exc:
        return _make_result(summary="Rollback failed", errors=[str(exc)])


@mcp.tool()
async def get_status(manifest_path: str) -> dict[str, Any]:
    """Get the current status of launched entities.

    Args:
        manifest_path: Path to the launch manifest.json.
    """
    try:
        validated_path = validate_manifest_path(manifest_path)

        import httpx

        from adflow.platforms import get_adapter
        from adflow.status import get_status as do_get_status

        access_token = os.environ.get("META_ACCESS_TOKEN", "")
        if not access_token:
            return _make_result(
                summary="Status check failed",
                errors=["META_ACCESS_TOKEN not set in environment"],
            )

        async_client = httpx.AsyncClient()
        try:
            adapter = get_adapter("meta", access_token=access_token, client=async_client)
            result = await do_get_status(validated_path, adapter)

            entities = [
                {
                    "type": e.entity_type,
                    "id": e.platform_id,
                    "name": e.name,
                    "status": e.status,
                }
                for e in result.entities
            ]

            return _make_result(
                summary=result.summary,
                warnings=result.warnings,
                errors=result.errors,
                entities=entities,
            )
        finally:
            await async_client.aclose()

    except AdflowError as exc:
        return _make_result(summary="Status check failed", errors=[str(exc)])


@mcp.tool()
async def list_launches(launches_dir: str = "launches") -> dict[str, Any]:
    """List all launches in the launches directory.

    Args:
        launches_dir: Path to the launches directory.
    """
    try:
        launches_path = Path(launches_dir)
        if not launches_path.exists():
            return _make_result(summary="No launches directory found")

        manifests = sorted(launches_path.glob("*/manifest.json"))
        if not manifests:
            return _make_result(summary="No launches found")

        launches = []
        for mp in manifests:
            try:
                data = json.loads(mp.read_text(encoding="utf-8"))
                launches.append({
                    "directory": mp.parent.name,
                    "plan_name": data.get("plan_name", "?"),
                    "launched_at": data.get("launched_at", "?"),
                    "entity_count": len(data.get("entities", [])),
                    "manifest_path": str(mp),
                })
            except Exception:
                launches.append({
                    "directory": mp.parent.name,
                    "error": "Could not read manifest",
                })

        return _make_result(
            summary=f"Found {len(launches)} launch(es)",
            launches=launches,
        )

    except Exception as exc:
        return _make_result(summary="List failed", errors=[str(exc)])


if __name__ == "__main__":
    mcp.run(transport="stdio")
