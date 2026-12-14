"""Patch verified competitor facts into data/competitor_profiles.json and merge fact sheet."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from schemas.models import CompetitorProfile, PriceRangeEUR
from scripts.merge_fact_sheet import merge_fact_sheet
from scripts.step2_collect_and_extract import (
    DEFAULT_FACT_SHEET_MD,
    DEFAULT_MANUAL_YAML,
    DEFAULT_PROFILES_JSON,
)


def patch_profiles(
    profiles_json: Path = DEFAULT_PROFILES_JSON,
    manual_yaml: Path = DEFAULT_MANUAL_YAML,
    fact_sheet_md: Path = DEFAULT_FACT_SHEET_MD,
) -> list[CompetitorProfile]:
    """Apply verified pricing and positioning corrections and regenerate fact sheet."""
    raw_list = json.loads(profiles_json.read_text(encoding="utf-8"))
    profiles = [CompetitorProfile(**item) for item in raw_list]
    updated: list[CompetitorProfile] = []

    for prof in profiles:
        if prof.competitor_id == "vibemakers":
            prof = prof.model_copy(
                update={
                    "target_age_bracket": "Young adults / 20s-30s social cohorts (not strictly 18-21)",
                    "trip_style_and_vibe": (
                        "Social group travel for young strangers ('Viaggi di Gruppo tra Sconosciuti per Giovani') "
                        "focused on peer connections and comfort-zone adventures in destinations like Sri Lanka, Bali, India, and Madeira."
                    ),
                    "alcohol_party_positioning": (
                        "Social group vibe; zero-alcohol policy is NOT stated or enforced on the website."
                    ),
                    "digital_detox_or_phone_rules": (
                        "Phone-detox or minimal-phone rules are NOT stated on the website."
                    ),
                    "notable_gaps_for_18_21_rite_of_passage": [
                        "Zero-alcohol and minimal-phone rules are not explicitly enforced.",
                        "Lacks parent-facing safety structure, tour-operator reassurance, and strict 18-21 post-maturita cohorting.",
                        "Social bonding focus rather than hands-on fieldwork or real-world challenges.",
                    ],
                }
            )
        elif prof.competitor_id == "utravel":
            prof = prof.model_copy(
                update={
                    "price_range_eur": PriceRangeEUR(
                        min_eur=460,
                        max_eur=3560,
                        typical_duration_days=7,
                        flights_excluded=False,
                        cassa_comune_eur_estimate=None,
                        pricing_notes=(
                            "~EUR 460-710 for 5-8d European/island packages with flight; "
                            "~EUR 1,270-3,560 for long-haul/adventure tours; optional excursions and add-ons separate."
                        ),
                    ),
                    "hidden_or_extra_costs": [
                        "Optional excursions and destination add-ons",
                        "Meals/personal extras not included in base club package",
                    ],
                }
            )
        elif prof.competitor_id == "avventure_nel_mondo":
            prof = prof.model_copy(
                update={
                    "price_range_eur": PriceRangeEUR(
                        min_eur=1200,
                        max_eur=2800,
                        typical_duration_days=12,
                        flights_excluded=False,
                        cassa_comune_eur_estimate=None,
                        pricing_notes=(
                            "~EUR 1,200-2,800+ typical base package (often flight-inclusive), "
                            "excluding mandatory local cassa comune and personal meals."
                        ),
                    ),
                    "hidden_or_extra_costs": [
                        "Mandatory local cassa comune managed on site",
                        "Personal meals (except main dinner where noted) and optional activity supplements (diving, sailing, volunteer projects)",
                        "Single room supplements where available",
                    ],
                }
            )

        # Re-validate after update to preserve strict schema & zero-PII guarantees
        updated.append(CompetitorProfile(**prof.model_dump()))

    profiles_json.write_text(
        json.dumps([p.model_dump(mode="json") for p in updated], indent=2),
        encoding="utf-8",
    )
    merged, _ = merge_fact_sheet(
        profiles_json=profiles_json,
        manual_yaml=manual_yaml,
        output_md=fact_sheet_md,
    )
    return merged


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Patch verified competitor facts and regenerate docs/competitor_fact_sheet.md."
    )
    parser.add_argument("--profiles-json", type=Path, default=DEFAULT_PROFILES_JSON)
    parser.add_argument("--manual-yaml", type=Path, default=DEFAULT_MANUAL_YAML)
    parser.add_argument("--fact-sheet-md", type=Path, default=DEFAULT_FACT_SHEET_MD)
    args = parser.parse_args()

    merged = patch_profiles(
        profiles_json=args.profiles_json,
        manual_yaml=args.manual_yaml,
        fact_sheet_md=args.fact_sheet_md,
    )
    print(f"Patched competitor profiles and regenerated {args.fact_sheet_md} ({len(merged)} profiles).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
