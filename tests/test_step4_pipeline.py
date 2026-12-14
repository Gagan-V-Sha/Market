"""Offline unit tests for Steps 3-5 (merge_fact_sheet.py & step4_analyze_voc_and_gaps.py)."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from schemas.models import (
    AnonymizedReviewInsight,
    PainPointCategory,
    ReviewPlatform,
    VocExtractionPayload,
)
from scripts.merge_fact_sheet import merge_fact_sheet
from scripts.step4_analyze_voc_and_gaps import (
    PositioningAnglesPayload,
    cluster_and_score_insights,
    load_and_scrub_reviews,
    run_step4_and_5,
)


def test_load_and_scrub_reviews_skips_example_rows_and_scrubs_pii(tmp_path: Path) -> None:
    csv_file = tmp_path / "reviews.csv"
    csv_file.write_text(
        "\n".join(
            [
                "competitor_name,source_platform,date_approx,rating_1_to_5,review_text",
                'EXAMPLE_ROW: WeRoad,trustpilot_manual,2026-07,2,"Example text"',
                'WeRoad,trustpilot_manual,2026-06,1,"Email test@user.it and @bad_handle at https://x.com/u"',
                'WeRoad,,,1,"Blank metadata fallback test"',
            ]
        ),
        encoding="utf-8",
    )

    rows, skipped = load_and_scrub_reviews(csv_file, include_examples=False)
    assert skipped == 1
    assert len(rows) == 2
    assert "test@user.it" not in rows[0]["review_text"]
    assert "@bad_handle" not in rows[0]["review_text"]
    assert "https://x.com/u" not in rows[0]["review_text"]
    assert rows[1]["source_platform"] == ReviewPlatform.OTHER_PUBLIC_MANUAL
    assert len(rows[1]["date_approx"]) == 7


def test_cluster_and_score_insights_computes_deterministic_gap_score() -> None:
    ins1 = AnonymizedReviewInsight(
        competitor_name="WeRoad",
        source_platform=ReviewPlatform.TRUSTPILOT_MANUAL,
        date_approx="2026-07",
        rating_1_to_5=2,
        pain_point_category=PainPointCategory.PRICING_HIDDEN_COSTS,
        one_line_complaint="Hidden cassa comune doubled total trip price",
        desired_experience="Transparent all-in price.",
        severity_1_to_5=5,
        is_recent_2025_2026=True,
    )
    ins2 = AnonymizedReviewInsight(
        competitor_name="Avventure nel Mondo",
        source_platform=ReviewPlatform.REDDIT_MANUAL,
        date_approx="2026-04",
        rating_1_to_5=2,
        pain_point_category=PainPointCategory.PRICING_HIDDEN_COSTS,
        one_line_complaint="Unexpected cassa comune doubled trip price",
        desired_experience="Upfront cost cap.",
        severity_1_to_5=3,
        is_recent_2025_2026=True,
    )
    clusters = cluster_and_score_insights([ins1, ins2], similarity_threshold=0.25)
    assert len(clusters) == 1
    c = clusters[0]
    assert c.mention_count == 2
    assert c.avg_severity == 4.0
    assert c.recency_multiplier == 1.5
    assert c.gap_score == 12.0  # 2 * 4.0 * 1.5

    # Stricter threshold splits less-similar phrasings cleanly
    split_clusters = cluster_and_score_insights([ins1, ins2], similarity_threshold=0.95)
    assert len(split_clusters) == 2


def test_merge_fact_sheet_combines_step2_and_pending_manual(tmp_path: Path) -> None:
    manual_yaml = tmp_path / "manual.yaml"
    manual_yaml.write_text(
        """
manual_competitors:
  - completed: false
    competitor_id: weroad
    competitor_name: "WeRoad"
""",
        encoding="utf-8",
    )
    out_md = tmp_path / "fact_sheet.md"
    profiles, pending = merge_fact_sheet(
        profiles_json=Path("data/competitor_profiles.json"),
        manual_yaml=manual_yaml,
        output_md=out_md,
    )
    assert len(profiles) == 4
    assert len(pending) == 1
    text = out_md.read_text(encoding="utf-8")
    assert "WeRoad" in text
    assert "Non-Automated Domains Pending Manual Notes" in text


def test_run_step4_and_5_cleans_real_csv_and_writes_matrix(tmp_path: Path) -> None:
    csv_file = tmp_path / "reviews.csv"
    csv_file.write_text(
        "\n".join(
            [
                "competitor_name,source_platform,date_approx,rating_1_to_5,review_text",
                'WeRoad,trustpilot_manual,2026-07,2,"Cassa comune added huge hidden costs."',
                'FUN! / WeHaveFun,google_manual,2024-08,1,"Constant clubbing and alcohol pressure."',
            ]
        ),
        encoding="utf-8",
    )
    voc_json = tmp_path / "voc.json"
    matrix_md = tmp_path / "matrix.md"

    mock_client = MagicMock()

    def _parse(**kwargs):
        schema = kwargs["response_format"]
        if schema is VocExtractionPayload:
            user_content = kwargs["messages"][1]["content"]
            if "Cassa comune" in user_content:
                parsed = VocExtractionPayload(
                    pain_point_category=PainPointCategory.PRICING_HIDDEN_COSTS,
                    one_line_complaint="Hidden cassa comune costs inflated trip budget",
                    desired_experience="Upfront all-inclusive pricing.",
                    severity_1_to_5=4,
                    is_recent_2025_2026=True,
                )
            else:
                parsed = VocExtractionPayload(
                    pain_point_category=PainPointCategory.PARTY_ALCOHOL_MISMATCH,
                    one_line_complaint="Heavy clubbing and alcohol pressure ruined experience",
                    desired_experience="Zero-alcohol formative immersion.",
                    severity_1_to_5=5,
                    is_recent_2025_2026=False,
                )
        else:
            parsed = PositioningAnglesPayload(
                top_3_angles=["Angle 1", "Angle 2", "Angle 3"],
                executive_summary="Clear white space for zero-alcohol 18-21 post-maturita trips.",
            )
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(parsed=parsed))])

    mock_client.beta.chat.completions.parse.side_effect = _parse

    insights, clusters = run_step4_and_5(
        config_path=Path("config/competitors.yaml"),
        profiles_json=Path("data/competitor_profiles.json"),
        manual_yaml=Path("data/manual_notes.yaml"),
        reviews_csv=csv_file,
        voc_json=voc_json,
        matrix_md=matrix_md,
        demo_examples=False,
        llm_client=mock_client,
    )

    assert len(insights) == 2
    assert len(clusters) == 2
    assert voc_json.exists()
    assert matrix_md.exists()
    # Real CSV rows must be wiped to header-only after extraction
    assert csv_file.read_text(encoding="utf-8").strip() == (
        "competitor_name,source_platform,date_approx,rating_1_to_5,review_text"
    )
    matrix_text = matrix_md.read_text(encoding="utf-8")
    assert "Picus Travel" in matrix_text
    assert "Angle 1" in matrix_text
