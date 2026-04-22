from __future__ import annotations

import hashlib
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from adflow.errors import ManifestError, redact
from adflow.platforms.base import CreatedEntity, EntityType
from adflow.spec import Plan

logger = logging.getLogger("adflow.manifest")

MANIFEST_VERSION = "1"


def compute_plan_hash(plan: Plan) -> str:
    """Compute SHA-256 hash of the canonical JSON representation of a Plan.

    Used to detect plan drift between lint and launch (CLAUDE.md §0.6).
    """
    canonical = json.dumps(
        plan.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def _entity_to_dict(entity: CreatedEntity) -> dict[str, str]:
    """Serialize a CreatedEntity to a manifest-compatible dict."""
    d = {
        "entity_type": entity.entity_type.value,
        "platform_id": entity.platform_id,
        "name": entity.name,
    }
    if entity.parent_id:
        d["parent_id"] = entity.parent_id
    return d


def write_manifest(
    plan: Plan,
    entities: list[CreatedEntity],
    launches_dir: str | Path = "launches",
) -> Path:
    """Write a manifest file atomically.

    Creates a directory under launches/ named <ISO8601>-<plan_name>/
    and writes manifest.json inside it.

    Returns the path to the written manifest.
    """
    launches_dir = Path(launches_dir)
    if not launches_dir.exists():
        launches_dir.mkdir(parents=True, exist_ok=True)

    # Build directory name: ISO8601 timestamp + plan name
    now = datetime.now(timezone.utc)
    ts = now.strftime("%Y-%m-%dT%H-%M-%S")
    safe_name = plan.plan_name.replace(" ", "-").replace("/", "-")
    dir_name = f"{ts}-{safe_name}"
    manifest_dir = launches_dir / dir_name
    manifest_dir.mkdir(parents=True, exist_ok=True)

    manifest_path = manifest_dir / "manifest.json"
    tmp_path = manifest_dir / "manifest.json.tmp"

    manifest_data: dict[str, Any] = {
        "version": MANIFEST_VERSION,
        "plan_name": plan.plan_name,
        "plan_hash": compute_plan_hash(plan),
        "platform": plan.platform,
        "account_id": plan.account_id,
        "launched_at": now.isoformat(),
        "entities": [_entity_to_dict(e) for e in entities],
    }

    # Atomic write: write to tmp, then os.replace (CLAUDE.md §5 Manifests)
    try:
        tmp_path.write_text(
            json.dumps(manifest_data, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        os.replace(tmp_path, manifest_path)
    except OSError as exc:
        msg = f"Failed to write manifest: {exc}"
        raise ManifestError(msg) from exc

    logger.info("Wrote manifest to %s", manifest_path)
    return manifest_path


def read_manifest(manifest_path: str | Path) -> dict[str, Any]:
    """Read and validate a manifest file.

    Raises ManifestError if the file is missing, malformed, or has an
    unsupported version.
    """
    manifest_path = Path(manifest_path)

    if not manifest_path.exists():
        msg = f"Manifest not found: {manifest_path}"
        raise ManifestError(msg)

    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        msg = f"Could not read manifest: {exc}"
        raise ManifestError(msg) from exc

    if not isinstance(raw, dict):
        msg = "Manifest must be a JSON object"
        raise ManifestError(msg)

    version = raw.get("version")
    if version != MANIFEST_VERSION:
        msg = f"Unsupported manifest version: {version!r} (expected {MANIFEST_VERSION!r})"
        raise ManifestError(msg)

    required_fields = ["plan_name", "plan_hash", "platform", "account_id", "launched_at", "entities"]
    for field in required_fields:
        if field not in raw:
            msg = f"Manifest missing required field: {field!r}"
            raise ManifestError(msg)

    return raw


def parse_entities_from_manifest(manifest: dict[str, Any]) -> list[CreatedEntity]:
    """Parse CreatedEntity objects from a manifest dict."""
    entities: list[CreatedEntity] = []
    for raw_entity in manifest.get("entities", []):
        entity_type_str = raw_entity.get("entity_type", "")
        try:
            entity_type = EntityType(entity_type_str)
        except ValueError:
            logger.warning("Unknown entity type in manifest: %r", entity_type_str)
            continue

        entities.append(
            CreatedEntity(
                entity_type=entity_type,
                platform_id=raw_entity["platform_id"],
                name=raw_entity.get("name", ""),
                parent_id=raw_entity.get("parent_id", ""),
            )
        )

    return entities


def validate_manifest_path(path: str | Path, launches_base: str | Path = "launches") -> Path:
    """Validate that a manifest path is inside the launches directory.

    Rejects path traversal, symlinks escaping, and absolute paths outside launches/.
    CLAUDE.md §0.10: MCP destructive tools validate paths.
    """
    path = Path(path)
    launches_base = Path(launches_base).resolve()

    try:
        resolved = path.resolve()
    except OSError as exc:
        msg = f"Could not resolve path: {exc}"
        raise ManifestError(msg) from exc

    if not str(resolved).startswith(str(launches_base)):
        msg = (
            f"Path {str(path)!r} resolves outside launches directory. "
            f"Resolved: {str(resolved)!r}, required base: {str(launches_base)!r}"
        )
        raise ManifestError(msg)

    return resolved
