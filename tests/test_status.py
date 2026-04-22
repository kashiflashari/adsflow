from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from adflow.platforms.base import EntityStatus, EntityType
from adflow.status import get_status


def _write_test_manifest(tmp_path: Path) -> Path:
    manifest_dir = tmp_path / "test-launch"
    manifest_dir.mkdir()
    manifest_path = manifest_dir / "manifest.json"
    manifest_data = {
        "version": "1",
        "plan_name": "test",
        "plan_hash": "abc123",
        "platform": "meta",
        "account_id": "act_123",
        "launched_at": "2026-01-15T00:00:00+00:00",
        "entities": [
            {"entity_type": "campaign", "platform_id": "camp_1", "name": "Campaign 1"},
            {"entity_type": "adset", "platform_id": "adset_1", "name": "AdSet 1", "parent_id": "camp_1"},
            {"entity_type": "ad", "platform_id": "ad_1", "name": "Ad 1", "parent_id": "adset_1"},
            {"entity_type": "image", "platform_id": "hash_1", "name": "Image 1"},
        ],
    }
    manifest_path.write_text(json.dumps(manifest_data))
    return manifest_path


class TestGetStatus:
    @pytest.mark.asyncio
    async def test_status_all_paused(self, tmp_path: Path) -> None:
        manifest_path = _write_test_manifest(tmp_path)
        adapter = AsyncMock()
        adapter.get_entity_status = AsyncMock(return_value=EntityStatus.PAUSED)

        result = await get_status(manifest_path, adapter)

        assert result.plan_name == "test"
        assert len(result.entities) == 4  # 3 pauseable + 1 image
        assert result.errors == []

        # Image should have "uploaded" status
        image_entity = [e for e in result.entities if e.entity_type == "image"][0]
        assert image_entity.status == "uploaded"

        # Others should be PAUSED
        other_entities = [e for e in result.entities if e.entity_type != "image"]
        assert all(e.status == "PAUSED" for e in other_entities)

    @pytest.mark.asyncio
    async def test_status_with_errors(self, tmp_path: Path) -> None:
        manifest_path = _write_test_manifest(tmp_path)
        adapter = AsyncMock()
        adapter.get_entity_status = AsyncMock(side_effect=Exception("API error"))

        result = await get_status(manifest_path, adapter)

        # Errors should be captured as warnings, not crash
        assert len(result.warnings) > 0
        error_entities = [e for e in result.entities if e.status == "error"]
        assert len(error_entities) > 0
