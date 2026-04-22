from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

import httpx

from adflow.errors import PlatformError, redact
from adflow.platforms.base import (
    AbstractAdapter,
    CreatedEntity,
    EntityStatus,
    EntityType,
)

logger = logging.getLogger("adflow.platforms.meta")

# Graph API version — pinned. See Meta changelog before bumping.
# Current: v21.0 (pinned for v0.1.0 stability)
GRAPH_API_VERSION = "v21.0"
GRAPH_API_BASE = f"https://graph.facebook.com/{GRAPH_API_VERSION}"

# HTTP settings (CLAUDE.md §0.8)
REQUEST_TIMEOUT = 30.0
MAX_RETRIES = 1
BACKOFF_BASE = 2.0

# Status value used for all entity creation (CLAUDE.md §0.1)
_CREATION_STATUS = "PAUSED"

# Objective mapping: adflow name -> Meta API name
_OBJECTIVE_MAP = {
    "conversions": "OUTCOME_SALES",
    "traffic": "OUTCOME_TRAFFIC",
    "awareness": "OUTCOME_AWARENESS",
    "engagement": "OUTCOME_ENGAGEMENT",
    "leads": "OUTCOME_LEADS",
    "app_promotion": "OUTCOME_APP_PROMOTION",
}

# Reverse status mapping: Meta API -> EntityStatus
_STATUS_MAP = {
    "PAUSED": EntityStatus.PAUSED,
    "ACTIVE": EntityStatus.ACTIVE,
    "DELETED": EntityStatus.DELETED,
    "ARCHIVED": EntityStatus.ARCHIVED,
}


async def _request_with_retry(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    **kwargs: Any,
) -> httpx.Response:
    """Make an HTTP request with timeout, retry on 429/5xx, exponential backoff.

    Every external HTTP call has a 30s timeout and one retry (CLAUDE.md §0.8).
    """
    last_exc: Exception | None = None

    for attempt in range(1 + MAX_RETRIES):
        try:
            response = await client.request(
                method,
                url,
                timeout=REQUEST_TIMEOUT,
                **kwargs,
            )

            if response.status_code == 429 or response.status_code >= 500:
                if attempt < MAX_RETRIES:
                    wait = BACKOFF_BASE ** attempt
                    logger.warning(
                        "Request to %s returned %d, retrying in %.1fs",
                        redact(url),
                        response.status_code,
                        wait,
                    )
                    await asyncio.sleep(wait)
                    continue
                # Last attempt, fall through to error handling below

            if response.status_code >= 400:
                body = response.text
                logger.error(
                    "API error %d from %s: %s",
                    response.status_code,
                    redact(url),
                    redact(body),
                )
                msg = f"API returned {response.status_code}: {redact(body)}"
                raise PlatformError(msg)

            return response

        except httpx.TimeoutException as exc:
            last_exc = exc
            if attempt < MAX_RETRIES:
                wait = BACKOFF_BASE ** attempt
                logger.warning(
                    "Timeout on %s, retrying in %.1fs", redact(url), wait
                )
                await asyncio.sleep(wait)
                continue
            break
        except PlatformError:
            raise
        except httpx.HTTPError as exc:
            last_exc = exc
            if attempt < MAX_RETRIES:
                wait = BACKOFF_BASE ** attempt
                logger.warning(
                    "HTTP error on %s: %s, retrying in %.1fs",
                    redact(url),
                    redact(str(exc)),
                    wait,
                )
                await asyncio.sleep(wait)
                continue
            break

    msg = f"Request to {redact(url)} failed after {MAX_RETRIES + 1} attempts"
    if last_exc:
        msg += f": {redact(str(last_exc))}"
    raise PlatformError(msg)


class MetaAdapter(AbstractAdapter):
    """Meta (Facebook) Marketing API adapter.

    Uses Graph API via httpx.AsyncClient. All entities created with status=PAUSED.
    """

    def __init__(
        self,
        access_token: str,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._access_token = access_token
        self._client = client or httpx.AsyncClient()
        self._owns_client = client is None

    async def close(self) -> None:
        """Close the HTTP client if we own it."""
        if self._owns_client:
            await self._client.aclose()

    def _params(self, **extra: Any) -> dict[str, Any]:
        """Build request params with access token."""
        return {"access_token": self._access_token, **extra}

    async def validate_credentials(self) -> bool:
        """Verify the access token is valid by calling /me."""
        url = f"{GRAPH_API_BASE}/me"
        response = await _request_with_retry(
            self._client, "GET", url, params=self._params()
        )
        data = response.json()
        if "id" not in data:
            msg = "Credential validation failed: no 'id' in response"
            raise PlatformError(msg)
        logger.info("Credentials valid for user %s", data.get("name", data["id"]))
        return True

    async def upload_image(
        self,
        account_id: str,
        image_path: str,
        image_name: str,
    ) -> str:
        """Upload an image to the ad account. Returns the image hash."""
        url = f"{GRAPH_API_BASE}/{account_id}/adimages"
        img = Path(image_path)
        if not img.exists():
            msg = f"Image file not found: {image_path}"
            raise PlatformError(msg)

        with open(img, "rb") as f:
            files = {"filename": (img.name, f, "image/png")}
            response = await _request_with_retry(
                self._client,
                "POST",
                url,
                params=self._params(),
                files=files,
            )

        data = response.json()
        images = data.get("images", {})
        if not images:
            msg = f"Image upload returned no images: {redact(str(data))}"
            raise PlatformError(msg)

        # The key is the filename, value contains the hash
        image_info = next(iter(images.values()))
        image_hash = image_info.get("hash", "")
        if not image_hash:
            msg = f"Image upload returned no hash: {redact(str(data))}"
            raise PlatformError(msg)

        logger.info("Uploaded image %r -> hash %s", image_name, image_hash)
        return image_hash

    async def create_campaign(
        self,
        account_id: str,
        name: str,
        objective: str,
        *,
        special_ad_categories: list[str] | None = None,
    ) -> CreatedEntity:
        """Create a campaign with status=PAUSED."""
        url = f"{GRAPH_API_BASE}/{account_id}/campaigns"

        meta_objective = _OBJECTIVE_MAP.get(objective)
        if meta_objective is None:
            msg = f"Unknown objective: {objective!r}"
            raise PlatformError(msg)

        params = self._params(
            name=name,
            objective=meta_objective,
            status=_CREATION_STATUS,
            special_ad_categories=special_ad_categories or [],
        )

        response = await _request_with_retry(
            self._client, "POST", url, params=params
        )
        data = response.json()
        campaign_id = data.get("id", "")
        if not campaign_id:
            msg = f"Campaign creation returned no ID: {redact(str(data))}"
            raise PlatformError(msg)

        logger.info("Created campaign %r -> %s (PAUSED)", name, campaign_id)
        return CreatedEntity(
            entity_type=EntityType.CAMPAIGN,
            platform_id=campaign_id,
            name=name,
        )

    async def create_adset(
        self,
        account_id: str,
        campaign_id: str,
        name: str,
        daily_budget: int,
        targeting: dict,
        billing_event: str,
        optimization_goal: str,
        bid_strategy: str,
    ) -> CreatedEntity:
        """Create an ad set with status=PAUSED."""
        url = f"{GRAPH_API_BASE}/{account_id}/adsets"

        import json

        params = self._params(
            campaign_id=campaign_id,
            name=name,
            daily_budget=daily_budget,
            targeting=json.dumps(targeting),
            billing_event=billing_event,
            optimization_goal=optimization_goal,
            bid_strategy=bid_strategy,
            status=_CREATION_STATUS,
        )

        response = await _request_with_retry(
            self._client, "POST", url, params=params
        )
        data = response.json()
        adset_id = data.get("id", "")
        if not adset_id:
            msg = f"Adset creation returned no ID: {redact(str(data))}"
            raise PlatformError(msg)

        logger.info("Created adset %r -> %s (PAUSED)", name, adset_id)
        return CreatedEntity(
            entity_type=EntityType.ADSET,
            platform_id=adset_id,
            name=name,
            parent_id=campaign_id,
        )

    async def create_ad(
        self,
        account_id: str,
        adset_id: str,
        name: str,
        creative_spec: dict,
    ) -> CreatedEntity:
        """Create an ad with status=PAUSED."""
        url = f"{GRAPH_API_BASE}/{account_id}/ads"

        import json

        params = self._params(
            adset_id=adset_id,
            name=name,
            creative=json.dumps(creative_spec),
            status=_CREATION_STATUS,
        )

        response = await _request_with_retry(
            self._client, "POST", url, params=params
        )
        data = response.json()
        ad_id = data.get("id", "")
        if not ad_id:
            msg = f"Ad creation returned no ID: {redact(str(data))}"
            raise PlatformError(msg)

        logger.info("Created ad %r -> %s (PAUSED)", name, ad_id)
        return CreatedEntity(
            entity_type=EntityType.AD,
            platform_id=ad_id,
            name=name,
            parent_id=adset_id,
        )

    async def pause_entity(
        self,
        entity_id: str,
        entity_type: EntityType,
    ) -> bool:
        """Pause an entity. Safe to call on already-paused entities."""
        url = f"{GRAPH_API_BASE}/{entity_id}"
        params = self._params(status="PAUSED")

        response = await _request_with_retry(
            self._client, "POST", url, params=params
        )
        data = response.json()
        success = data.get("success", False)

        if success:
            logger.info("Paused %s %s", entity_type.value, entity_id)
        else:
            logger.warning(
                "Pause request for %s %s returned: %s",
                entity_type.value,
                entity_id,
                redact(str(data)),
            )

        return bool(success)

    async def get_entity_status(
        self,
        entity_id: str,
        entity_type: EntityType,
    ) -> EntityStatus:
        """Query the current status of an entity."""
        url = f"{GRAPH_API_BASE}/{entity_id}"
        params = self._params(fields="status")

        response = await _request_with_retry(
            self._client, "GET", url, params=params
        )
        data = response.json()
        raw_status = data.get("status", "")
        return _STATUS_MAP.get(raw_status, EntityStatus.UNKNOWN)
