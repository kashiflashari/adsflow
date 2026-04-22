from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from adflow.launcher import dry_run, launch
from adflow.linter.base import Severity
from adflow.linter.static import run_static_lint
from adflow.loader import load_plan
from adflow.manifest import read_manifest
from adflow.platforms.base import CreatedEntity, EntityType
from adflow.rollback import rollback
from adflow.validator import validate_plan

EXAMPLES_DIR = Path(__file__).parent.parent / "examples"


class TestEndToEndCleanPlan:
    """Full pipeline on the clean example plan."""

    def test_load_validate_lint(self) -> None:
        """Load -> validate -> static lint with no errors."""
        plan = load_plan(EXAMPLES_DIR / "plan.example.yml")

        # Validate
        errors = validate_plan(plan)
        assert errors == [], f"Unexpected validation errors: {errors}"

        # Static lint
        findings = run_static_lint(plan)
        lint_errors = [f for f in findings if f.severity == Severity.ERROR]
        assert lint_errors == [], f"Unexpected lint errors: {lint_errors}"

    @pytest.mark.asyncio
    async def test_dry_run(self) -> None:
        result = await dry_run(
            EXAMPLES_DIR / "plan.example.yml",
            skip_policy_lint=True,
        )
        assert result.plan_name == "q1-acquisition"
        assert result.total_entities > 0
        assert result.errors == []

    @pytest.mark.asyncio
    async def test_full_launch_and_rollback(self, tmp_path: Path) -> None:
        """Full launch with mock adapter, then rollback."""
        adapter = AsyncMock()
        adapter.upload_image = AsyncMock(return_value="img_hash")
        adapter.create_campaign = AsyncMock(
            return_value=CreatedEntity(EntityType.CAMPAIGN, "camp_1", "Q1 Acquisition - Cold")
        )
        adapter.create_adset = AsyncMock(
            side_effect=[
                CreatedEntity(EntityType.ADSET, "adset_1", "US 25-54 Interest", parent_id="camp_1"),
                CreatedEntity(EntityType.ADSET, "adset_2", "US 25-54 Broad", parent_id="camp_1"),
            ]
        )
        adapter.create_ad = AsyncMock(
            side_effect=[
                CreatedEntity(EntityType.AD, "ad_1", "Hero Image v1", parent_id="adset_1"),
                CreatedEntity(EntityType.AD, "ad_2", "Hero Image v2", parent_id="adset_2"),
            ]
        )
        adapter.pause_entity = AsyncMock(return_value=True)

        # Launch
        result = await launch(
            EXAMPLES_DIR / "plan.example.yml",
            adapter,
            skip_policy_lint=True,
            launches_dir=tmp_path,
        )

        assert result.success
        assert Path(result.manifest_path).exists()

        # Read manifest
        manifest = read_manifest(result.manifest_path)
        assert manifest["plan_name"] == "q1-acquisition"
        assert len(manifest["entities"]) > 0

        # Rollback
        rollback_result = await rollback(result.manifest_path, adapter)
        assert rollback_result["paused_count"] > 0
        assert rollback_result["errors"] == []


class TestEndToEndViolationPlan:
    """The violation plan should fail validation and lint."""

    def test_validation_fails(self) -> None:
        plan = load_plan(EXAMPLES_DIR / "plan.policy-violation.yml")
        errors = validate_plan(plan)
        assert len(errors) > 0, "Expected validation errors for violation plan"

    def test_lint_has_errors(self) -> None:
        plan = load_plan(EXAMPLES_DIR / "plan.policy-violation.yml")
        findings = run_static_lint(plan)
        lint_errors = [f for f in findings if f.severity == Severity.ERROR]
        assert len(lint_errors) > 0, "Expected lint errors for violation plan"


class TestSafetyInvariants:
    """Tests for CLAUDE.md §0 invariants."""

    def test_no_active_status_in_src(self) -> None:
        """grep -rEi 'status.*ACTIVE' src/ should find no created entities."""
        src_dir = Path(__file__).parent.parent / "src"
        violations = []

        for py_file in src_dir.rglob("*.py"):
            content = py_file.read_text(encoding="utf-8")
            lines = content.splitlines()
            for i, line in enumerate(lines, 1):
                # Look for status assignments that set ACTIVE
                # Exclude: enum definitions, status mapping reads, comments
                if "ACTIVE" in line and "status" in line.lower():
                    # Skip enum definitions and status mappings (reads, not writes)
                    if any(ok in line for ok in [
                        "EntityStatus.ACTIVE",
                        '"ACTIVE": EntityStatus',
                        "'ACTIVE': EntityStatus",
                        "# ",
                        "ACTIVE = ",
                    ]):
                        continue
                    # This would be a creation with ACTIVE status
                    if "ACTIVE" in line and ("=" in line or "status" in line.lower()):
                        # Further filter: only flag if it looks like a creation
                        if "create" in line.lower() or "status=" in line.lower():
                            violations.append(f"{py_file}:{i}: {line.strip()}")

        assert violations == [], f"Found ACTIVE status in creation paths:\n" + "\n".join(violations)
