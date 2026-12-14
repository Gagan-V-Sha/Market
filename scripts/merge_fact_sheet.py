"""Step 3: Merge automated Step 2 profiles with manual_notes.yaml into docs/competitor_fact_sheet.md."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from schemas.models import CompetitorProfile
from scripts.step2_collect_and_extract import (
    DEFAULT_FACT_SHEET_MD,
    DEFAULT_MANUAL_YAML,
    DEFAULT_PROFILES_JSON,
    load_completed_manual_profiles,
    render_fact_sheet_markdown,
)


def merge_fact_sheet(
    profiles_json: Path = DEFAULT_PROFILES_JSON,
    manual_yaml: Path = DEFAULT_MANUAL_YAML,
    output_md: Path = DEFAULT_FACT_SHEET_MD,
) -> tuple[list[CompetitorProfile], list[str]]:
    """Validate automated and manual CompetitorProfiles and regenerate fact sheet."""
    by_id: dict[str, CompetitorProfile] = {}

    if profiles_json.exists():
        raw_profiles = json.loads(profiles_json.read_text(encoding="utf-8"))
        if not isinstance(raw_profiles, list):
            raise ValueError(f"Expected JSON list in {profiles_json}")
        for item in raw_profiles:
            prof = CompetitorProfile(**item)
            by_id[prof.competitor_id] = prof

    for manual_prof in load_completed_manual_profiles(manual_yaml):
        by_id[manual_prof.competitor_id] = manual_prof

    pending_manual: list[str] = []
    if manual_yaml.exists():
        raw_manual = yaml.safe_load(manual_yaml.read_text(encoding="utf-8")) or {}
        for entry in raw_manual.get("manual_competitors") or []:
            if isinstance(entry, dict) and not entry.get("completed"):
                pending_manual.append(str(entry.get("competitor_name", entry.get("competitor_id", ""))))

    merged_profiles = list(by_id.values())
    md_text = render_fact_sheet_markdown(merged_profiles)
    if pending_manual:
        md_text += (
            "\n## Non-Automated Domains Pending Manual Notes\n"
            + "\n".join(
                f"- **{name}** (excluded from automated scraping under § 44b UrhG / HTTP 403 gate)"
                for name in pending_manual
            )
            + "\n"
        )

    output_md.parent.mkdir(parents=True, exist_ok=True)
    output_md.write_text(md_text, encoding="utf-8")
    return merged_profiles, pending_manual


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Merge automated profiles and manual_notes.yaml into docs/competitor_fact_sheet.md."
    )
    parser.add_argument("--profiles-json", type=Path, default=DEFAULT_PROFILES_JSON)
    parser.add_argument("--manual-yaml", type=Path, default=DEFAULT_MANUAL_YAML)
    parser.add_argument("--output-md", type=Path, default=DEFAULT_FACT_SHEET_MD)
    args = parser.parse_args()

    profiles, pending = merge_fact_sheet(
        profiles_json=args.profiles_json,
        manual_yaml=args.manual_yaml,
        output_md=args.output_md,
    )
    print(
        f"Merged {len(profiles)} validated competitor profiles into {args.output_md} "
        f"({len(pending)} non-automated competitors pending manual notes)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
