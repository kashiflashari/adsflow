from __future__ import annotations

import abc
import enum
from dataclasses import dataclass


class EntityStatus(enum.Enum):
    """Platform-agnostic entity status."""

    PAUSED = "PAUSED"
    ACTIVE = "ACTIVE"
    DELETED = "DELETED"
    ARCHIVED = "ARCHIVED"
    UNKNOWN = "UNKNOWN"


class EntityType(enum.Enum):
    """Types of ad platform entities."""

    CAMPAIGN = "campaign"
    ADSET = "adset"
    AD = "ad"
    IMAGE = "image"


@dataclass(frozen=True)
class CreatedEntity:
    """Record of an entity created on the platform."""

    entity_type: EntityType
    platform_id: str
    name: str
    parent_id: str = ""


class AbstractAdapter(abc.ABC):
    """Platform adapter interface.

    All methods are async. Returns platform-agnostic types only —
    IDs are str, statuses are EntityStatus.
    """

    @abc.abstractmethod
    async def validate_credentials(self) -> bool:
        """Verify that the configured credentials are valid.

        Returns True if valid, raises PlatformError otherwise.
        """

    @abc.abstractmethod
    async def upload_image(
        self,
        account_id: str,
        image_path: str,
        image_name: str,
    ) -> str:
        """Upload an image creative and return its platform ID (hash).

        Should deduplicate by image hash when the platform supports it.
        """

    @abc.abstractmethod
    async def create_campaign(
        self,
        account_id: str,
        name: str,
        objective: str,
        *,
        special_ad_categories: list[str] | None = None,
    ) -> CreatedEntity:
        """Create a campaign with status=PAUSED. Returns the created entity."""

    @abc.abstractmethod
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
        """Create an ad set with status=PAUSED. Returns the created entity."""

    @abc.abstractmethod
    async def create_ad(
        self,
        account_id: str,
        adset_id: str,
        name: str,
        creative_spec: dict,
    ) -> CreatedEntity:
        """Create an ad with status=PAUSED. Returns the created entity."""

    @abc.abstractmethod
    async def pause_entity(
        self,
        entity_id: str,
        entity_type: EntityType,
    ) -> bool:
        """Pause an entity. Safe to call on already-paused entities.

        Returns True if the entity is now paused.
        """

    @abc.abstractmethod
    async def get_entity_status(
        self,
        entity_id: str,
        entity_type: EntityType,
    ) -> EntityStatus:
        """Query the current status of an entity on the platform."""
