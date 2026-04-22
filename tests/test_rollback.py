from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from adflow.errors import RollbackError
from adflow.rollback import rollback


def _write_test_manifest(tmp_path: Path) -> Path:
    """Write a test manifest file."""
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


class TestRollback:
    @pytest.mark.asyncio
    async def test_successful_rollback(self, tmp_path: Path) -> None:
        manifest_path = _write_test_manifest(tmp_path)
        adapter = AsyncMock()
        adapter.pause_entity = AsyncMock(return_value=True)

        result = await rollback(manifest_path, adapter)

        assert result["paused_count"] == 3  # campaign + adset + ad (not image)
        assert result["total_count"] == 3
        assert result["errors"] == []

        # Check rollback manifest was written
        rollback_files = list(manifest_path.parent.glob("rolled-back-*.json"))
        assert len(rollback_files) == 1

    @pytest.mark.asyncio
    async def test_rollback_reverse_order(self, tmp_path: Path) -> None:
        """Entities should be paused in reverse order: ads -> adsets -> campaigns."""
        manifest_path = _write_test_manifest(tmp_path)
        adapter = AsyncMock()
        adapter.pause_entity = AsyncMock(return_value=True)

        await rollback(manifest_path, adapter)

        # Check order of pause calls
        calls = adapter.pause_entity.call_args_list
        entity_types = [call.kwargs.get("entity_type") or call.args[1] for call in calls]

        from adflow.platforms.base import EntityType

        assert entity_types[0] == EntityType.AD
        assert entity_types[1] == EntityType.ADSET
        assert entity_types[2] == EntityType.CAMPAIGN

    @pytest.mark.asyncio
    async def test_rollback_partial_failure(self, tmp_path: Path) -> None:
        """Rollback should continue even if some entities fail to pause."""
        manifest_path = _write_test_manifest(tmp_path)
        adapter = AsyncMock()
        adapter.pause_entity = AsyncMock(
            side_effect=[True, Exception("API error"), True]
        )

        result = await rollback(manifest_path, adapter)
        assert result["paused_count"] == 2
        assert result["total_count"] == 3
        assert len(result["errors"]) == 1

    @pytest.mark.asyncio
    async def test_rollback_empty_manifest(self, tmp_path: Path) -> None:
        manifest_dir = tmp_path / "empty-launch"
        manifest_dir.mkdir()
        manifest_path = manifest_dir / "manifest.json"
        manifest_path.write_text(json.dumps({
            "version": "1",
            "plan_name": "empty",
            "plan_hash": "abc",
            "platform": "meta",
            "account_id": "act_123",
            "launched_at": "2026-01-15T00:00:00",
            "entities": [],
        }))

        adapter = AsyncMock()
        with pytest.raises(RollbackError, match="no entities"):
            await rollback(manifest_path, adapter)

    @pytest.mark.asyncio
    async def test_rollback_manifest_not_edited(self, tmp_path: Path) -> None:
        """Original manifest should not be modified (append-only)."""
        manifest_path = _write_test_manifest(tmp_path)
        original_content = manifest_path.read_text()

        adapter = AsyncMock()
        adapter.pause_entity = AsyncMock(return_value=True)

        await rollback(manifest_path, adapter)

        assert manifest_path.read_text() == original_content
