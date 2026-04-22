from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
import respx

from adflow.errors import PlatformError
from adflow.platforms.base import EntityStatus, EntityType
from adflow.platforms.meta import GRAPH_API_BASE, MetaAdapter

FIXTURES_DIR = Path(__file__).parent / "fixtures" / "meta"


def _load_fixture(name: str) -> dict:
    return json.loads((FIXTURES_DIR / name).read_text())


@pytest.fixture
def adapter() -> MetaAdapter:
    return MetaAdapter(access_token="test_token_123")


class TestValidateCredentials:
    @respx.mock
    @pytest.mark.asyncio
    async def test_valid_credentials(self, adapter: MetaAdapter) -> None:
        respx.get(f"{GRAPH_API_BASE}/me").mock(
            return_value=httpx.Response(200, json=_load_fixture("me.json"))
        )
        result = await adapter.validate_credentials()
        assert result is True

    @respx.mock
    @pytest.mark.asyncio
    async def test_invalid_credentials(self, adapter: MetaAdapter) -> None:
        respx.get(f"{GRAPH_API_BASE}/me").mock(
            return_value=httpx.Response(200, json={})
        )
        with pytest.raises(PlatformError, match="no 'id'"):
            await adapter.validate_credentials()


class TestUploadImage:
    @respx.mock
    @pytest.mark.asyncio
    async def test_upload_success(self, adapter: MetaAdapter, tmp_path: Path) -> None:
        img_path = tmp_path / "test.png"
        from PIL import Image
        Image.new("RGB", (100, 100)).save(img_path)

        respx.post(f"{GRAPH_API_BASE}/act_123/adimages").mock(
            return_value=httpx.Response(200, json=_load_fixture("image_upload.json"))
        )
        result = await adapter.upload_image("act_123", str(img_path), "test")
        assert result == "abc123def456"

    @pytest.mark.asyncio
    async def test_upload_file_not_found(self, adapter: MetaAdapter) -> None:
        with pytest.raises(PlatformError, match="not found"):
            await adapter.upload_image("act_123", "/nonexistent.png", "test")


class TestCreateCampaign:
    @respx.mock
    @pytest.mark.asyncio
    async def test_create_success(self, adapter: MetaAdapter) -> None:
        respx.post(f"{GRAPH_API_BASE}/act_123/campaigns").mock(
            return_value=httpx.Response(200, json=_load_fixture("campaign_create.json"))
        )
        entity = await adapter.create_campaign(
            "act_123", "Test Campaign", "conversions"
        )
        assert entity.platform_id == "123456789"
        assert entity.entity_type == EntityType.CAMPAIGN

        # Verify PAUSED status was sent
        request = respx.calls.last.request
        assert "PAUSED" in str(request.url)

    @respx.mock
    @pytest.mark.asyncio
    async def test_unknown_objective(self, adapter: MetaAdapter) -> None:
        with pytest.raises(PlatformError, match="Unknown objective"):
            await adapter.create_campaign("act_123", "Test", "unknown_objective")


class TestCreateAdSet:
    @respx.mock
    @pytest.mark.asyncio
    async def test_create_success(self, adapter: MetaAdapter) -> None:
        respx.post(f"{GRAPH_API_BASE}/act_123/adsets").mock(
            return_value=httpx.Response(200, json=_load_fixture("adset_create.json"))
        )
        entity = await adapter.create_adset(
            account_id="act_123",
            campaign_id="123456789",
            name="Test AdSet",
            daily_budget=5000,
            targeting={"age_min": 25, "age_max": 54},
            billing_event="IMPRESSIONS",
            optimization_goal="CONVERSIONS",
            bid_strategy="LOWEST_COST_WITHOUT_CAP",
        )
        assert entity.platform_id == "234567890"
        assert entity.entity_type == EntityType.ADSET
        assert entity.parent_id == "123456789"


class TestCreateAd:
    @respx.mock
    @pytest.mark.asyncio
    async def test_create_success(self, adapter: MetaAdapter) -> None:
        respx.post(f"{GRAPH_API_BASE}/act_123/ads").mock(
            return_value=httpx.Response(200, json=_load_fixture("ad_create.json"))
        )
        entity = await adapter.create_ad(
            account_id="act_123",
            adset_id="234567890",
            name="Test Ad",
            creative_spec={"creative_id": "111"},
        )
        assert entity.platform_id == "345678901"
        assert entity.entity_type == EntityType.AD


class TestPauseEntity:
    @respx.mock
    @pytest.mark.asyncio
    async def test_pause_success(self, adapter: MetaAdapter) -> None:
        respx.post(f"{GRAPH_API_BASE}/123456789").mock(
            return_value=httpx.Response(200, json=_load_fixture("pause_success.json"))
        )
        result = await adapter.pause_entity("123456789", EntityType.CAMPAIGN)
        assert result is True


class TestGetEntityStatus:
    @respx.mock
    @pytest.mark.asyncio
    async def test_get_status(self, adapter: MetaAdapter) -> None:
        respx.get(f"{GRAPH_API_BASE}/123456789").mock(
            return_value=httpx.Response(200, json=_load_fixture("entity_status.json"))
        )
        status = await adapter.get_entity_status("123456789", EntityType.CAMPAIGN)
        assert status == EntityStatus.PAUSED


class TestRetryLogic:
    @respx.mock
    @pytest.mark.asyncio
    async def test_retry_on_429(self, adapter: MetaAdapter) -> None:
        route = respx.get(f"{GRAPH_API_BASE}/me")
        route.side_effect = [
            httpx.Response(429, json={"error": "rate limited"}),
            httpx.Response(200, json=_load_fixture("me.json")),
        ]
        result = await adapter.validate_credentials()
        assert result is True
        assert route.call_count == 2

    @respx.mock
    @pytest.mark.asyncio
    async def test_retry_on_500(self, adapter: MetaAdapter) -> None:
        route = respx.get(f"{GRAPH_API_BASE}/me")
        route.side_effect = [
            httpx.Response(500, json={"error": "server error"}),
            httpx.Response(200, json=_load_fixture("me.json")),
        ]
        result = await adapter.validate_credentials()
        assert result is True

    @respx.mock
    @pytest.mark.asyncio
    async def test_no_retry_on_400(self, adapter: MetaAdapter) -> None:
        respx.get(f"{GRAPH_API_BASE}/me").mock(
            return_value=httpx.Response(400, json={"error": "bad request"})
        )
        with pytest.raises(PlatformError, match="400"):
            await adapter.validate_credentials()
