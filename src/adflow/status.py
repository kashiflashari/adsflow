from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from adflow.errors import redact
from adflow.manifest import parse_entities_from_manifest, read_manifest
from adflow.platforms.base import AbstractAdapter, EntityStatus, EntityType

logger = logging.getLogger("adflow.status")


@dataclass
class EntityStatusRow:
    """A single row in the status table."""

    entity_type: str
    platform_id: str
    name: str
    status: str
    parent_id: str = ""


@dataclass
class StatusResult:
    """Result of a status query."""

    plan_name: str
    platform: str
    account_id: str
    launched_at: str
    entities: list[EntityStatusRow] = field(default_factory=list)
    summary: str = ""
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


async def get_status(
    manifest_path: str | Path,
    adapter: AbstractAdapter,
) -> StatusResult:
    """Read a manifest and query the platform for current entity states.

    Returns a structured result with entity status rows.
    """
    manifest = read_manifest(manifest_path)

    result = StatusResult(
        plan_name=manifest["plan_name"],
        platform=manifest["platform"],
        account_id=manifest["account_id"],
        launched_at=manifest["launched_at"],
    )

    entities = parse_entities_from_manifest(manifest)

    for entity in entities:
        # Images don't have a status to query
        if entity.entity_type == EntityType.IMAGE:
            result.entities.append(
                EntityStatusRow(
                    entity_type=entity.entity_type.value,
                    platform_id=entity.platform_id,
                    name=entity.name,
                    status="uploaded",
                )
            )
            continue

        try:
            status = await adapter.get_entity_status(
                entity_id=entity.platform_id,
                entity_type=entity.entity_type,
            )
            result.entities.append(
                EntityStatusRow(
                    entity_type=entity.entity_type.value,
                    platform_id=entity.platform_id,
                    name=entity.name,
                    status=status.value,
                    parent_id=entity.parent_id,
                )
            )
        except Exception as exc:
            logger.warning(
                "Could not get status for %s %s: %s",
                entity.entity_type.value,
                entity.platform_id,
                redact(str(exc)),
            )
            result.entities.append(
                EntityStatusRow(
                    entity_type=entity.entity_type.value,
                    platform_id=entity.platform_id,
                    name=entity.name,
                    status="error",
                    parent_id=entity.parent_id,
                )
            )
            result.warnings.append(
                f"Could not query {entity.entity_type.value} {entity.platform_id}"
            )

    result.summary = (
        f"Plan {result.plan_name!r}: {len(result.entities)} entities, "
        f"launched {result.launched_at}"
    )
    return result
