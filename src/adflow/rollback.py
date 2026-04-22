from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from adflow.errors import RollbackError, redact
from adflow.manifest import parse_entities_from_manifest, read_manifest
from adflow.platforms.base import AbstractAdapter, EntityType

logger = logging.getLogger("adflow.rollback")


async def rollback(
    manifest_path: str | Path,
    adapter: AbstractAdapter,
) -> dict[str, Any]:
    """Roll back a launch by pausing all entities in reverse order.

    Reads the manifest, pauses entities in reverse creation order
    (ads → adsets → campaigns), and writes a rollback manifest as a sibling file.

    Resilient to partial failures: logs errors but continues with remaining entities.
    CLAUDE.md §0.4: Manifests are append-only. Rollback writes a NEW file.
    """
    manifest_path = Path(manifest_path)
    manifest = read_manifest(manifest_path)
    entities = parse_entities_from_manifest(manifest)

    if not entities:
        msg = "Manifest contains no entities to roll back"
        raise RollbackError(msg)

    logger.info(
        "Rolling back %d entities from manifest %s",
        len(entities),
        manifest_path.name,
    )

    # Reverse order: ads first, then adsets, then campaigns
    # Images don't need to be paused
    pauseable_entities = [
        e for e in entities if e.entity_type in (EntityType.AD, EntityType.ADSET, EntityType.CAMPAIGN)
    ]

    # Sort by type priority: AD > ADSET > CAMPAIGN
    type_order = {EntityType.AD: 0, EntityType.ADSET: 1, EntityType.CAMPAIGN: 2}
    pauseable_entities.sort(key=lambda e: type_order.get(e.entity_type, 99))

    results: list[dict[str, Any]] = []
    errors: list[str] = []

    for entity in pauseable_entities:
        try:
            success = await adapter.pause_entity(
                entity_id=entity.platform_id,
                entity_type=entity.entity_type,
            )
            results.append({
                "entity_type": entity.entity_type.value,
                "platform_id": entity.platform_id,
                "name": entity.name,
                "paused": success,
            })
            if not success:
                errors.append(
                    f"Pause returned false for {entity.entity_type.value} "
                    f"{entity.platform_id} ({entity.name})"
                )
        except Exception as exc:
            logger.error(
                "Failed to pause %s %s: %s",
                entity.entity_type.value,
                entity.platform_id,
                redact(str(exc)),
            )
            results.append({
                "entity_type": entity.entity_type.value,
                "platform_id": entity.platform_id,
                "name": entity.name,
                "paused": False,
                "error": redact(str(exc)),
            })
            errors.append(
                f"Error pausing {entity.entity_type.value} "
                f"{entity.platform_id}: {redact(str(exc))}"
            )

    # Write rollback manifest as a sibling file (CLAUDE.md §0.4)
    now = datetime.now(timezone.utc)
    rollback_filename = f"rolled-back-{now.strftime('%Y-%m-%dT%H-%M-%S')}.json"
    rollback_path = manifest_path.parent / rollback_filename

    rollback_data = {
        "original_manifest": manifest_path.name,
        "rolled_back_at": now.isoformat(),
        "results": results,
        "errors": errors,
    }

    rollback_path.write_text(
        json.dumps(rollback_data, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    paused_count = sum(1 for r in results if r.get("paused"))
    summary = (
        f"Rolled back {paused_count}/{len(pauseable_entities)} entities. "
        f"Rollback manifest: {rollback_path}"
    )
    logger.info(summary)

    return {
        "summary": summary,
        "rollback_manifest": str(rollback_path),
        "paused_count": paused_count,
        "total_count": len(pauseable_entities),
        "errors": errors,
        "warnings": [],
    }
