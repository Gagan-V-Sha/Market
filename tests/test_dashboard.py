"""Unit tests for layman-friendly bilingual scripts/build_dashboard.py."""

import json
import re
from pathlib import Path

import pytest

from scripts.build_dashboard import (
    _POSITIONING_LAYOUT,
    _assert_no_pii_in_html,
    build_dashboard,
    build_dashboard_payload,
)


def test_build_dashboard_includes_all_seven_no_destinations_or_compliance_box(
    tmp_path: Path,
) -> None:
    out_html = tmp_path / "index.html"
    generated = build_dashboard(output_html=out_html)

    assert generated.exists()
    html = generated.read_text(encoding="utf-8")
    assert len(html) > 5000
    assert "<!DOCTYPE html>" in html

    for expected_name in (
        "WeRoad",
        "Utravel",
        "Vibemakers",
        "FUN! / WeHaveFun",
        "SiVola",
        "WWF Travel - Vacanze Giovani 18-21",
        "Avventure nel Mondo",
    ):
        assert expected_name in html

    # No specific destination names, Picus Travel, or compliance box in website
    for forbidden_word in ("Morocco", "Kenya", "New York", "Marocco", "Picus Travel", "Privacy & Legal Check", "PRIVACY & LEGAL CHECK"):
        assert forbidden_word not in html

    # Layman-friendly badges & simple graph explanation
    assert "From Their Website" in html
    assert "Public Market Info" in html
    assert "How to read this chart:" in html
    assert "Come leggere il grafico:" in html
    assert "There is no upper cap" in html
    assert "automated_pass" not in html
    assert "manual_summary_seeded" not in html
    assert "TF-IDF" not in html
    assert "§ 44b" not in html

    # EN/IT coverage on all 4 tabs (Tab 4 pitch/questions removed)
    assert 'id="lang-en"' in html
    assert 'id="lang-it"' in html
    assert "4. How We Win &amp; Next Steps" in html
    assert "4. Come Vincere e Prossimi Passi" in html
    assert "Ready-to-Use Pitch" not in html
    assert 'data-tab="kit"' not in html
    assert "1. Daytime Phone-Free + 20-Minute Evening Check-In" in html
    assert "1. Telefono Spento di Giorno + 20 Minuti la Sera" in html

    # Mobile-friendly responsive layout hooks
    assert 'name="viewport"' in html
    assert "overflow-x-auto" in html
    assert 'id="voc-mobile-cards"' in html
    assert "min-height: 44px" in html

    # Zero emails
    assert not re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", html)
    assert "Our Idea" in html


def test_positioning_map_points_are_well_spaced() -> None:
    coords = [(v["x"], v["y"]) for v in _POSITIONING_LAYOUT.values()]
    for i in range(len(coords)):
        for j in range(i + 1, len(coords)):
            dx = coords[i][0] - coords[j][0]
            dy = coords[i][1] - coords[j][1]
            assert (dx * dx + dy * dy) ** 0.5 >= 14


def test_build_dashboard_handles_populated_voc_clusters(tmp_path: Path) -> None:
    voc_file = tmp_path / "voc.json"
    voc_file.write_text(
        json.dumps(
            {
                "generated_date": "2026-12-14",
                "insight_count": 3,
                "clusters": [
                    {
                        "cluster_id": 1,
                        "pain_point_category": "pricing_hidden_costs",
                        "representative_complaint": "Hidden cassa comune doubled total cost",
                        "desired_experiences": ["Transparent all-in pricing"],
                        "competitors_affected": ["WeRoad"],
                        "mention_count": 3,
                        "avg_severity": 4.5,
                        "recency_multiplier": 1.5,
                        "gap_score": 20.25,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    payload = build_dashboard_payload(voc_json=voc_file)
    assert payload["competitor_count"] == 7
    assert len(payload["voc"]["clusters"]) == 1
    assert payload["voc"]["clusters"][0]["category_label_en"] == "Surprise Extra Costs"
    assert payload["voc"]["clusters"][0]["category_label_it"] == "Costi Nascosti e Extra"


def test_assert_no_pii_in_html_blocks_emails_and_handles() -> None:
    with pytest.raises(ValueError, match="email address"):
        _assert_no_pii_in_html("<p>Contact alice@example.com</p>")

    with pytest.raises(ValueError, match="@handle"):
        _assert_no_pii_in_html("<p>Follow @creator_name</p>")
