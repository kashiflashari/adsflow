from __future__ import annotations

import json
from pathlib import Path

import pytest

from adflow.errors import ManifestError
from adflow.manifest import (
    compute_plan_hash,
    parse_entities_from_manifest,
    read_manifest,
    validate_manifest_path,
    write_manifest,
)
from adflow.platforms.base import CreatedEntity, EntityType
from adflow.spec import Plan


class TestComputePlanHash:
    def test_deterministic(self, sample_plan: Plan) -> None:
        h1 = compute_plan_hash(sample_plan)
        h2 = compute_plan_hash(sample_plan)
        assert h1 == h2
        assert len(h1) == 64  # SHA-256 hex digest


class TestWriteManifest:
    def test_write_and_read(self, sample_plan: Plan, tmp_path: Path) -> None:
        entities = [
            CreatedEntity(EntityType.CAMPAIGN, "123", "Test Campaign"),
            CreatedEntity(EntityType.ADSET, "234", "Test AdSet", parent_id="123"),
            CreatedEntity(EntityType.AD, "345", "Test Ad", parent_id="234"),
        ]

        manifest_path = write_manifest(sample_plan, entities, launches_dir=tmp_path)
        assert manifest_path.exists()
        assert manifest_path.name == "manifest.json"

        data = json.loads(manifest_path.read_text())
        assert data["version"] == "1"
        assert data["plan_name"] == "test-plan"
        assert len(data["entities"]) == 3

    def test_no_tmp_file_left(self, sample_plan: Plan, tmp_path: Path) -> None:
        write_manifest(sample_plan, [], launches_dir=tmp_path)
        # No .tmp files should remain
        tmp_files = list(tmp_path.rglob("*.tmp"))
        assert tmp_files == []


class TestReadManifest:
    def test_read_valid(self, tmp_path: Path) -> None:
        manifest_data = {
            "version": "1",
            "plan_name": "test",
            "plan_hash": "abc123",
            "platform": "meta",
            "account_id": "act_123",
            "launched_at": "2026-01-15T00:00:00",
            "entities": [],
        }
        manifest_path = tmp_path / "manifest.json"
        manifest_path.write_text(json.dumps(manifest_data))

        result = read_manifest(manifest_path)
        assert result["plan_name"] == "test"

    def test_read_nonexistent(self) -> None:
        with pytest.raises(ManifestError, match="not found"):
            read_manifest("/nonexistent/manifest.json")

    def test_read_bad_version(self, tmp_path: Path) -> None:
        manifest_path = tmp_path / "manifest.json"
        manifest_path.write_text(json.dumps({"version": "99"}))
        with pytest.raises(ManifestError, match="Unsupported manifest version"):
            read_manifest(manifest_path)

    def test_read_missing_fields(self, tmp_path: Path) -> None:
        manifest_path = tmp_path / "manifest.json"
        manifest_path.write_text(json.dumps({"version": "1"}))
        with pytest.raises(ManifestError, match="missing required field"):
            read_manifest(manifest_path)


class TestParseEntities:
    def test_parse_entities(self) -> None:
        manifest = {
            "entities": [
                {"entity_type": "campaign", "platform_id": "123", "name": "C1"},
                {"entity_type": "adset", "platform_id": "234", "name": "AS1", "parent_id": "123"},
                {"entity_type": "ad", "platform_id": "345", "name": "A1", "parent_id": "234"},
            ]
        }
        entities = parse_entities_from_manifest(manifest)
        assert len(entities) == 3
        assert entities[0].entity_type == EntityType.CAMPAIGN
        assert entities[1].parent_id == "123"


class TestValidateManifestPath:
    def test_valid_path(self, tmp_path: Path) -> None:
        launches_dir = tmp_path / "launches"
        launches_dir.mkdir()
        manifest = launches_dir / "test" / "manifest.json"
        manifest.parent.mkdir()
        manifest.write_text("{}")

        result = validate_manifest_path(manifest, launches_base=launches_dir)
        assert result == manifest.resolve()

    def test_path_traversal_rejected(self, tmp_path: Path) -> None:
        launches_dir = tmp_path / "launches"
        launches_dir.mkdir()

        with pytest.raises(ManifestError, match="outside launches"):
            validate_manifest_path(
                tmp_path / "launches" / ".." / "etc" / "passwd",
                launches_base=launches_dir,
            )
