from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from adflow.errors import AdflowError, BudgetPolicyError, LintError, ValidationError
from adflow.launcher import dry_run, launch
from adflow.platforms.base import CreatedEntity, EntityType


@pytest.fixture
def mock_adapter() -> AsyncMock:
    adapter = AsyncMock()
    adapter.upload_image = AsyncMock(return_value="image_hash_123")
    adapter.create_campaign = AsyncMock(
        return_value=CreatedEntity(EntityType.CAMPAIGN, "camp_123", "Test Campaign")
    )
    adapter.create_adset = AsyncMock(
        return_value=CreatedEntity(
            EntityType.ADSET, "adset_234", "Test AdSet", parent_id="camp_123"
        )
    )
    adapter.create_ad = AsyncMock(
        return_value=CreatedEntity(
            EntityType.AD, "ad_345", "Test Ad", parent_id="adset_234"
        )
    )
    return adapter


class TestDryRun:
    @pytest.mark.asyncio
    async def test_clean_plan(self, clean_plan_path: Path) -> None:
        result = await dry_run(clean_plan_path, skip_policy_lint=True)
        assert result.plan_name == "test-clean"
        assert result.total_entities > 0
        assert result.total_daily_spend > 0
        assert result.errors == []

    @pytest.mark.asyncio
    async def test_bad_budget_plan(self, bad_plan_path: Path) -> None:
        result = await dry_run(bad_plan_path, skip_policy_lint=True)
        assert len(result.errors) > 0


class TestLaunch:
    @pytest.mark.asyncio
    async def test_successful_launch(
        self, clean_plan_path: Path, mock_adapter: AsyncMock, tmp_path: Path
    ) -> None:
        result = await launch(
            clean_plan_path,
            mock_adapter,
            skip_policy_lint=True,
            launches_dir=tmp_path,
        )
        assert result.success
        assert result.manifest_path
        assert len(result.entities) > 0

        # Verify manifest was written
        assert Path(result.manifest_path).exists()

    @pytest.mark.asyncio
    async def test_launch_blocked_by_budget(
        self, bad_plan_path: Path, mock_adapter: AsyncMock, tmp_path: Path
    ) -> None:
        with pytest.raises((LintError, BudgetPolicyError, ValidationError)):
            await launch(
                bad_plan_path,
                mock_adapter,
                skip_policy_lint=True,
                launches_dir=tmp_path,
            )

    @pytest.mark.asyncio
    async def test_launch_creates_paused_entities(
        self, clean_plan_path: Path, mock_adapter: AsyncMock, tmp_path: Path
    ) -> None:
        """Verify that the adapter is called (entities are created as PAUSED by the adapter)."""
        await launch(
            clean_plan_path,
            mock_adapter,
            skip_policy_lint=True,
            launches_dir=tmp_path,
        )
        # Adapter methods should have been called
        mock_adapter.upload_image.assert_called()
        mock_adapter.create_campaign.assert_called()
        mock_adapter.create_adset.assert_called()
        mock_adapter.create_ad.assert_called()
