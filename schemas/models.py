"""Pydantic v2 models for German/EU-compliant Italian youth travel intelligence.

Strictly enforces GDPR data minimization by forbidding extra keys, rejecting
known PII field names, and blocking email addresses, social @handles, or
identifying profile URLs inside free-text fields.
"""

from __future__ import annotations

import re
from datetime import date
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator, model_validator

FORBIDDEN_PII_KEYS: frozenset[str] = frozenset(
    {
        "username",
        "user_name",
        "author",
        "author_name",
        "reviewer",
        "reviewer_name",
        "real_name",
        "full_name",
        "first_name",
        "last_name",
        "coordinator_name",
        "guide_name",
        "profile_url",
        "avatar",
        "avatar_url",
        "email",
        "email_address",
        "contact_email",
        "phone",
        "phone_number",
        "handle",
        "social_handle",
        "ip_address",
        "booking_id",
        "order_id",
    }
)

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_HANDLE_RE = re.compile(r"(?<!\w)@[A-Za-z0-9_.]{2,}")
_URL_RE = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
_YEAR_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


class CompetitorTier(StrEnum):
    DIRECT_YOUTH_MATURITA = "direct_youth_maturita"
    SOCIAL_ADVENTURE_GROUP = "social_adventure_group"
    FORMATIVE_NATURE_VOLUNTEER = "formative_nature_volunteer"


class PainPointCategory(StrEnum):
    PRICING_HIDDEN_COSTS = "pricing_hidden_costs"
    PARTY_ALCOHOL_MISMATCH = "party_alcohol_mismatch"
    SUPERFICIAL_TOURIST_TRAP = "superficial_tourist_trap"
    SAFETY_OR_ORGANIZATION_GAP = "safety_or_organization_gap"
    COORDINATOR_DEPENDENCY = "coordinator_dependency"
    OTHER = "other"


class ReviewPlatform(StrEnum):
    TRUSTPILOT_MANUAL = "trustpilot_manual"
    REDDIT_MANUAL = "reddit_manual"
    REDDIT_PUBLIC = "reddit_public"
    GOOGLE_MANUAL = "google_manual"
    WEB_SEARCH_PUBLIC = "web_search_public"
    OTHER_PUBLIC_MANUAL = "other_public_manual"


def strip_inline_pii(text: str, strip_urls: bool = False) -> str:
    """Scrub email addresses, social @handles, and optionally URLs upon ingestion."""
    cleaned = _EMAIL_RE.sub("[redacted-email]", text)
    cleaned = _HANDLE_RE.sub("[redacted-handle]", cleaned)
    if strip_urls:
        cleaned = _URL_RE.sub("[redacted-url]", cleaned)
    return cleaned


def _assert_no_inline_pii(value: str, field_name: str) -> str:
    if _EMAIL_RE.search(value):
        raise ValueError(f"{field_name} must not contain email addresses.")
    if _HANDLE_RE.search(value):
        raise ValueError(f"{field_name} must not contain social @handles.")
    return value


class _ZeroPIIBaseModel(BaseModel):
    """Base model blocking unknown fields and PII payloads."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @model_validator(mode="before")
    @classmethod
    def _reject_pii_keys(cls, data: Any) -> Any:
        if isinstance(data, dict):
            flagged = sorted(
                key for key in data if str(key).lower() in FORBIDDEN_PII_KEYS
            )
            if flagged:
                raise ValueError(
                    f"Personal data fields are strictly forbidden: {', '.join(flagged)}"
                )
        return data

    @model_validator(mode="after")
    def _validate_all_string_fields_no_pii(self) -> _ZeroPIIBaseModel:
        for field_name in self.__class__.model_fields:
            value = getattr(self, field_name)
            if isinstance(value, str):
                _assert_no_inline_pii(value, field_name)
            elif isinstance(value, list):
                for idx, item in enumerate(value):
                    if isinstance(item, str):
                        _assert_no_inline_pii(item, f"{field_name}[{idx}]")
        return self


class PriceRangeEUR(_ZeroPIIBaseModel):
    """Structured pricing and local-kitty metadata in EUR."""

    min_eur: int | None = Field(default=None, ge=0, description="Lowest advertised trip price in EUR if stated.")
    max_eur: int | None = Field(default=None, ge=0, description="Highest advertised trip price in EUR if stated.")
    typical_duration_days: int | None = Field(default=None, ge=1, le=90)
    flights_excluded: bool = Field(
        default=True,
        description="Whether international/domestic flights are excluded from base price.",
    )
    cassa_comune_eur_estimate: int | None = Field(
        default=None,
        ge=0,
        description="Estimated mandatory/expected local shared kitty in EUR, if used.",
    )
    pricing_notes: str = Field(default="", max_length=400)

    @model_validator(mode="after")
    def _validate_bounds(self) -> PriceRangeEUR:
        if self.min_eur is not None and self.max_eur is not None and self.max_eur < self.min_eur:
            raise ValueError("max_eur must be greater than or equal to min_eur.")
        return self


class CompetitorExtractionPayload(_ZeroPIIBaseModel):
    """LLM-extracted structured insights from public competitor Markdown pages."""

    target_age_bracket: str = Field(
        ...,
        min_length=2,
        max_length=80,
        description="Advertised target age cohort, e.g. '18-25', '18-35', 'all ages', or 'unstated'.",
    )
    trip_style_and_vibe: str = Field(
        ...,
        min_length=5,
        max_length=500,
        description="Core travel format, group vibe, comfort level, and typical itinerary pace.",
    )
    price_range_eur: PriceRangeEUR
    hidden_or_extra_costs: list[str] = Field(
        default_factory=list,
        description="Excluded items or local extra costs (flights, cassa comune, insurance, transfers, activities).",
    )
    alcohol_party_positioning: str = Field(
        ...,
        min_length=3,
        max_length=300,
        description="How nightlife, drinking, or party culture is positioned (or absent).",
    )
    digital_detox_or_phone_rules: str = Field(
        ...,
        min_length=3,
        max_length=300,
        description="Any rules or norms on phone use, social content creation, or digital detox.",
    )
    parent_trust_and_safety_signals: list[str] = Field(
        default_factory=list,
        description="Explicit assurances for parents or risk-averse buyers (operator license, 24/7 support, local guides).",
    )
    notable_gaps_for_18_21_rite_of_passage: list[str] = Field(
        default_factory=list,
        description="Gaps vs. a zero-alcohol, low-phone, hands-on, out-of-comfort-zone post-maturita rite of passage.",
    )


class CompetitorProfile(CompetitorExtractionPayload):
    """Full validated strategic profile of an Italian youth travel competitor."""

    competitor_id: str = Field(..., min_length=2, max_length=64, pattern=r"^[a-z0-9_]+$")
    competitor_name: str = Field(..., min_length=2, max_length=120)
    category_tier: CompetitorTier
    base_url: HttpUrl
    source_urls_reviewed: list[str] = Field(default_factory=list)
    collection_mode: str = Field(
        default="automated_pass",
        description="'automated_pass' or 'manual_observation'.",
    )
    captured_date: date


class VocExtractionPayload(_ZeroPIIBaseModel):
    """LLM-extracted pain point structured payload from a single scrubbed review."""

    pain_point_category: PainPointCategory
    one_line_complaint: str = Field(
        ...,
        min_length=5,
        max_length=160,
        description="Concise de-identified complaint summary in at most 15 words.",
    )
    desired_experience: str = Field(
        ...,
        min_length=3,
        max_length=350,
        description="What the traveler or parent actually wanted instead.",
    )
    severity_1_to_5: int = Field(
        ...,
        ge=1,
        le=5,
        description="5 = caused churn/regret, 1 = minor annoyance.",
    )
    is_recent_2025_2026: bool = Field(
        ...,
        description="True if review date/context is from 2025 or 2026.",
    )

    @field_validator("one_line_complaint")
    @classmethod
    def _enforce_max_15_words(cls, value: str) -> str:
        words = value.split()
        if len(words) > 15:
            raise ValueError("one_line_complaint must be at most 15 words.")
        return value


class AnonymizedReviewInsight(VocExtractionPayload):
    """Aggregated, PII-stripped qualitative insight from a sampled public review."""

    competitor_name: str = Field(..., min_length=2, max_length=120)
    source_platform: ReviewPlatform
    date_approx: str = Field(
        ...,
        description="Coarse month bucket 'YYYY-MM' (no exact day or timestamp).",
    )
    rating_1_to_5: int = Field(..., ge=1, le=5)

    @field_validator("date_approx")
    @classmethod
    def _validate_year_month(cls, value: str) -> str:
        if not _YEAR_MONTH_RE.match(value):
            raise ValueError("date_approx must match 'YYYY-MM', e.g. '2026-06'.")
        return value
