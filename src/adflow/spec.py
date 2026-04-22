from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Targeting(BaseModel):
    """Ad set targeting specification."""

    model_config = ConfigDict(frozen=True)

    age_min: int = Field(ge=13, le=65, default=18)
    age_max: int = Field(ge=13, le=65, default=65)
    geos: list[str] = Field(min_length=1)
    interests: list[str] = Field(default_factory=list)
    custom_audiences: list[str] = Field(default_factory=list)
    excluded_custom_audiences: list[str] = Field(default_factory=list)


class Creative(BaseModel):
    """Creative asset definition referenced by ads."""

    model_config = ConfigDict(frozen=True)

    type: Literal["image"] = "image"
    image_path: str
    primary_text: str
    headline: str
    description: str = ""
    call_to_action: str = "LEARN_MORE"
    url: str


class Ad(BaseModel):
    """Single ad within an ad set."""

    model_config = ConfigDict(frozen=True)

    name: str
    creative_ref: str


class AdSet(BaseModel):
    """Ad set containing ads and targeting."""

    model_config = ConfigDict(frozen=True)

    name: str
    daily_budget: float = Field(gt=0)
    targeting: Targeting
    ads: list[Ad] = Field(min_length=1)
    billing_event: str = "IMPRESSIONS"
    optimization_goal: str = "CONVERSIONS"
    bid_strategy: str = "LOWEST_COST_WITHOUT_CAP"


class Campaign(BaseModel):
    """Campaign containing ad sets."""

    model_config = ConfigDict(frozen=True)

    name: str
    objective: str = "conversions"
    adsets: list[AdSet] = Field(min_length=1)


class BudgetCap(BaseModel):
    """A single budget cap rule."""

    model_config = ConfigDict(frozen=True)

    type: Literal["daily", "lifetime"]
    amount: float = Field(gt=0)


class BudgetPolicy(BaseModel):
    """Budget policy with caps and currency."""

    model_config = ConfigDict(frozen=True)

    daily_cap: float | None = Field(default=None, gt=0)
    lifetime_cap: float | None = Field(default=None, gt=0)
    currency: str = "USD"


class Plan(BaseModel):
    """Top-level plan schema — the single source of truth for a launch."""

    model_config = ConfigDict(frozen=True)

    plan_name: str
    platform: Literal["meta"]
    account_id: str
    budget_policy: BudgetPolicy
    campaigns: list[Campaign] = Field(min_length=1)
    creatives: dict[str, Creative]
    platform_overrides: dict[str, object] = Field(default_factory=dict)
