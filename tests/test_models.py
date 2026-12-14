"""Unit tests for GDPR-enforcing Pydantic v2 models in schemas/models.py."""

from datetime import date

import pytest
from pydantic import ValidationError

from schemas.models import (
    AnonymizedReviewInsight,
    CompetitorProfile,
    CompetitorTier,
    PainPointCategory,
    PriceRangeEUR,
    ReviewPlatform,
    VocExtractionPayload,
    strip_inline_pii,
)


def _valid_profile_payload() -> dict:
    return {
        "competitor_id": "utravel",
        "competitor_name": "Utravel",
        "category_tier": CompetitorTier.DIRECT_YOUTH_MATURITA,
        "base_url": "https://www.utravel.it",
        "target_age_bracket": "18-29",
        "trip_style_and_vibe": "Social youth club & adventure group trips.",
        "price_range_eur": {
            "min_eur": 750,
            "max_eur": 1450,
            "typical_duration_days": 8,
            "flights_excluded": True,
            "cassa_comune_eur_estimate": 150,
            "pricing_notes": "Base package excludes local extras.",
        },
        "hidden_or_extra_costs": ["Flights excluded", "Optional excursions"],
        "alcohol_party_positioning": "Social nightlife optional; not purely clubbing.",
        "digital_detox_or_phone_rules": "Unmanaged; WhatsApp groups used pre-trip.",
        "parent_trust_and_safety_signals": ["Registered tour operator", "24/7 assistance"],
        "notable_gaps_for_18_21_rite_of_passage": [
            "No phone-reduction rule",
            "Broad age cohort up to late 20s",
        ],
        "source_urls_reviewed": ["https://www.utravel.it/"],
        "collection_mode": "automated_pass",
        "captured_date": date(2026, 12, 14),
    }


def test_competitor_profile_accepts_valid_data() -> None:
    profile = CompetitorProfile(**_valid_profile_payload())
    assert profile.competitor_id == "utravel"
    assert profile.price_range_eur.min_eur == 750


@pytest.mark.parametrize(
    "pii_key",
    [
        "username",
        "author",
        "real_name",
        "coordinator_name",
        "profile_url",
        "avatar",
        "email",
        "contact_email",
        "handle",
    ],
)
def test_profile_rejects_pii_keys(pii_key: str) -> None:
    payload = _valid_profile_payload()
    payload[pii_key] = "sensitive-value"
    with pytest.raises(ValidationError, match="Personal data fields are strictly forbidden"):
        CompetitorProfile(**payload)


def test_profile_blocks_email_and_handles_in_text_fields() -> None:
    payload = _valid_profile_payload()
    payload["competitor_name"] = "Travel contact@example.com"
    with pytest.raises(ValidationError, match="email addresses"):
        CompetitorProfile(**payload)

    payload2 = _valid_profile_payload()
    payload2["target_age_bracket"] = "18-21 @coordinator"
    with pytest.raises(ValidationError, match="social @handles"):
        CompetitorProfile(**payload2)


def test_strip_inline_pii_scrubs_emails_handles_and_urls() -> None:
    raw = "Write to mario@agency.it, follow @travel_leader, or visit https://instagram.com/user123."
    cleaned = strip_inline_pii(raw, strip_urls=True)
    assert "mario@agency.it" not in cleaned
    assert "@travel_leader" not in cleaned
    assert "https://instagram.com/user123" not in cleaned


def test_price_range_rejects_inverted_bounds() -> None:
    with pytest.raises(ValidationError, match="max_eur must be greater than or equal to min_eur"):
        PriceRangeEUR(min_eur=1500, max_eur=900, typical_duration_days=7)


def test_review_insight_accepts_deidentified_data() -> None:
    insight = AnonymizedReviewInsight(
        competitor_name="WeRoad",
        source_platform=ReviewPlatform.TRUSTPILOT_MANUAL,
        date_approx="2026-07",
        rating_1_to_5=2,
        pain_point_category=PainPointCategory.PARTY_ALCOHOL_MISMATCH,
        one_line_complaint="Too much drinking pressure instead of real local immersion",
        desired_experience="More local immersion and daytime challenges instead of nightly clubs.",
        severity_1_to_5=4,
        is_recent_2025_2026=True,
    )
    assert insight.severity_1_to_5 == 4


def test_voc_payload_enforces_max_15_words() -> None:
    with pytest.raises(ValidationError, match="at most 15 words"):
        VocExtractionPayload(
            pain_point_category=PainPointCategory.OTHER,
            one_line_complaint="one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen",
            desired_experience="Clearer communication.",
            severity_1_to_5=3,
            is_recent_2025_2026=True,
        )


def test_review_insight_blocks_inline_email_and_handles() -> None:
    with pytest.raises(ValidationError, match="email addresses"):
        AnonymizedReviewInsight(
            competitor_name="WeRoad",
            source_platform=ReviewPlatform.TRUSTPILOT_MANUAL,
            date_approx="2026-07",
            rating_1_to_5=1,
            pain_point_category=PainPointCategory.PRICING_HIDDEN_COSTS,
            one_line_complaint="Hidden cassa comune fees",
            desired_experience="Contact john.doe@example.com for transparent pricing.",
            severity_1_to_5=5,
            is_recent_2025_2026=True,
        )

    with pytest.raises(ValidationError, match="social @handles"):
        AnonymizedReviewInsight(
            competitor_name="SiVola",
            source_platform=ReviewPlatform.REDDIT_MANUAL,
            date_approx="2026-05",
            rating_1_to_5=2,
            pain_point_category=PainPointCategory.COORDINATOR_DEPENDENCY,
            one_line_complaint="Creator @handle filmed reels all trip",
            desired_experience="Better group facilitation.",
            severity_1_to_5=4,
            is_recent_2025_2026=True,
        )


def test_review_insight_requires_year_month() -> None:
    with pytest.raises(ValidationError, match="YYYY-MM"):
        AnonymizedReviewInsight(
            competitor_name="Utravel",
            source_platform=ReviewPlatform.TRUSTPILOT_MANUAL,
            date_approx="2026-08-15",
            rating_1_to_5=2,
            pain_point_category=PainPointCategory.SUPERFICIAL_TOURIST_TRAP,
            one_line_complaint="Rushed stops with little depth",
            desired_experience="Slower pace.",
            severity_1_to_5=3,
            is_recent_2025_2026=True,
        )
