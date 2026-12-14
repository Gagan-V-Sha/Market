"""Steps 4 & 5: Local LM Studio VoC Extractor, TF-IDF Clusterer & White Space Matrix.

100% local execution (zero external network calls):
1. Verifies LM Studio at http://localhost:1234/v1/models.
2. Reads data/raw_reviews_input.csv (skipping EXAMPLE_ROW unless --demo-examples),
   scrubbing emails, @handles, and URLs before sending text to LM Studio.
3. Extracts structured AnonymizedReviewInsight records via OpenAI SDK.
4. Clusters complaints with scikit-learn TF-IDF + cosine similarity and computes
   deterministic gap_score = mention_count * avg_severity * recency_multiplier.
5. Saves data/voc_insights.json, resets data/raw_reviews_input.csv to header-only
   after real-row extraction succeeds, and writes docs/final_white_space_matrix.md.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
import yaml
from openai import OpenAI
from pydantic import BaseModel, ConfigDict, Field
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from schemas.models import (
    AnonymizedReviewInsight,
    CompetitorProfile,
    ReviewPlatform,
    VocExtractionPayload,
    strip_inline_pii,
)
from scripts.check_robots import load_config
from scripts.step2_collect_and_extract import (
    DEFAULT_CONFIG_PATH,
    DEFAULT_FACT_SHEET_MD,
    DEFAULT_LLM_API_KEY,
    DEFAULT_LLM_BASE_URL,
    DEFAULT_MANUAL_YAML,
    DEFAULT_PROFILES_JSON,
    load_completed_manual_profiles,
    preflight_llm_server,
)

DEFAULT_REVIEWS_CSV = Path("data/raw_reviews_input.csv")
DEFAULT_VOC_JSON = Path("data/voc_insights.json")
DEFAULT_MATRIX_MD = Path("docs/final_white_space_matrix.md")

CSV_COLUMNS = [
    "competitor_name",
    "source_platform",
    "date_approx",
    "rating_1_to_5",
    "review_text",
]

_VOC_SYSTEM_PROMPT = """You are a qualitative Voice-of-Customer analyst evaluating anonymized complaints about Italian youth/group travel operators.
Extract strictly structured pain-point data from the scrubbed review text:
- pain_point_category: one of pricing_hidden_costs, party_alcohol_mismatch, superficial_tourist_trap, safety_or_organization_gap, coordinator_dependency, other.
- one_line_complaint: concise English summary in MAX 12 words (translate Italian complaints into clear English), zero names/handles/URLs.
- desired_experience: concise English description of what the traveler or paying parent actually wanted instead.
- severity_1_to_5: integer 1 (minor annoyance) to 5 (caused churn, severe regret, or safety/trust breakdown).
- is_recent_2025_2026: true if date_approx is in 2025 or 2026, otherwise false.
"""


class PositioningAnglesPayload(BaseModel):
    """Structured top-3 positioning angles synthesized locally by LM Studio."""

    model_config = ConfigDict(extra="forbid")

    top_3_angles: list[str] = Field(
        ...,
        min_length=3,
        max_length=3,
        description="Three sharp launch positioning angles tailored to 18-21 graduates and entrepreneurial parents.",
    )
    executive_summary: str = Field(
        ...,
        min_length=20,
        max_length=1500,
        description="2-3 complete sentences summarizing the Italian youth-travel white space.",
    )


@dataclass
class PainPointCluster:
    """Deterministic Python-scored complaint cluster."""

    cluster_id: int
    pain_point_category: str
    representative_complaint: str
    desired_experiences: list[str]
    competitors_affected: list[str]
    mention_count: int
    avg_severity: float
    recency_multiplier: float
    gap_score: float


def _normalize_platform(raw_value: str) -> ReviewPlatform:
    val = raw_value.strip().lower()
    mapping = {
        "trustpilot": ReviewPlatform.TRUSTPILOT_MANUAL,
        "trustpilot_manual": ReviewPlatform.TRUSTPILOT_MANUAL,
        "reddit": ReviewPlatform.REDDIT_PUBLIC,
        "reddit_public": ReviewPlatform.REDDIT_PUBLIC,
        "reddit_manual": ReviewPlatform.REDDIT_MANUAL,
        "google": ReviewPlatform.GOOGLE_MANUAL,
        "google_manual": ReviewPlatform.GOOGLE_MANUAL,
        "google_reviews": ReviewPlatform.GOOGLE_MANUAL,
        "web_search": ReviewPlatform.WEB_SEARCH_PUBLIC,
        "web_search_public": ReviewPlatform.WEB_SEARCH_PUBLIC,
    }
    return mapping.get(val, ReviewPlatform.OTHER_PUBLIC_MANUAL)


def load_and_scrub_reviews(
    csv_path: Path,
    include_examples: bool = False,
) -> tuple[list[dict[str, Any]], int]:
    """Read raw_reviews_input.csv, skip EXAMPLE_ROWs unless requested, and scrub PII."""
    if not csv_path.exists():
        return [], 0

    df = pd.read_csv(csv_path, dtype=str).fillna("")
    missing = [col for col in CSV_COLUMNS if col not in df.columns]
    if missing:
        raise ValueError(f"Missing required CSV columns in {csv_path}: {', '.join(missing)}")

    rows_to_process: list[dict[str, Any]] = []
    skipped_examples = 0

    for _, row in df.iterrows():
        comp_raw = str(row["competitor_name"]).strip()
        if not comp_raw and not str(row["review_text"]).strip():
            continue
        is_example = comp_raw.upper().startswith("EXAMPLE_ROW")
        if is_example and not include_examples:
            skipped_examples += 1
            continue

        comp_clean = comp_raw.split(":", 1)[-1].strip() if is_example else comp_raw
        scrubbed_text = strip_inline_pii(str(row["review_text"]), strip_urls=True).strip()
        if not scrubbed_text:
            continue

        date_val = str(row["date_approx"]).strip() or date.today().strftime("%Y-%m")
        rating_raw = str(row["rating_1_to_5"]).strip() or "2"

        rows_to_process.append(
            {
                "competitor_name": strip_inline_pii(comp_clean, strip_urls=True),
                "source_platform": _normalize_platform(str(row["source_platform"])),
                "date_approx": date_val,
                "rating_1_to_5": int(rating_raw),
                "review_text": scrubbed_text,
                "is_example": is_example,
            }
        )

    return rows_to_process, skipped_examples


def _call_structured_llm(
    client: OpenAI,
    model_id: str,
    system_prompt: str,
    user_prompt: str,
    schema_cls: type[BaseModel],
) -> Any:
    try:
        completion = client.beta.chat.completions.parse(
            model=model_id,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            response_format=schema_cls,
            temperature=0.1,
        )
        parsed = completion.choices[0].message.parsed
        if parsed is None:
            raise ValueError("Empty parsed output")
        return parsed
    except Exception:
        resp = client.chat.completions.create(
            model=model_id,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            response_format={
                "type": "json_schema",
                "json_schema": {
                    "name": schema_cls.__name__,
                    "strict": True,
                    "schema": schema_cls.model_json_schema(),
                },
            },
            temperature=0.1,
        )
        return schema_cls.model_validate_json(resp.choices[0].message.content or "")


def extract_voc_insight(
    row: dict[str, Any],
    client: OpenAI,
    model_id: str,
) -> AnonymizedReviewInsight:
    """Use LM Studio to extract a validated AnonymizedReviewInsight from one scrubbed review."""
    user_prompt = (
        f"Competitor: {row['competitor_name']}\n"
        f"Date (YYYY-MM): {row['date_approx']}\n"
        f"Rating (1-5): {row['rating_1_to_5']}\n"
        f"Scrubbed Review Text:\n{row['review_text']}"
    )
    extracted: VocExtractionPayload = _call_structured_llm(
        client=client,
        model_id=model_id,
        system_prompt=_VOC_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        schema_cls=VocExtractionPayload,
    )
    # Clamp >15 words gracefully if a local model slightly exceeded word budget
    words = extracted.one_line_complaint.split()
    complaint_line = " ".join(words[:15])
    is_recent = extracted.is_recent_2025_2026 or row["date_approx"].startswith(("2025-", "2026-"))

    return AnonymizedReviewInsight(
        competitor_name=row["competitor_name"],
        source_platform=row["source_platform"],
        date_approx=row["date_approx"],
        rating_1_to_5=row["rating_1_to_5"],
        pain_point_category=extracted.pain_point_category,
        one_line_complaint=complaint_line,
        desired_experience=extracted.desired_experience,
        severity_1_to_5=extracted.severity_1_to_5,
        is_recent_2025_2026=is_recent,
    )


def cluster_and_score_insights(
    insights: list[AnonymizedReviewInsight],
    similarity_threshold: float = 0.16,
) -> list[PainPointCluster]:
    """Cluster similar one-line complaints with TF-IDF cosine similarity and compute gap_score."""
    if not insights:
        return []

    texts = [ins.one_line_complaint for ins in insights]
    vectorizer = TfidfVectorizer(ngram_range=(1, 2), min_df=1, stop_words="english")
    tfidf = vectorizer.fit_transform(texts)
    sim_matrix = cosine_similarity(tfidf)

    assigned = [False] * len(insights)
    clusters_raw: list[list[int]] = []

    for i in range(len(insights)):
        if assigned[i]:
            continue
        group = [i]
        assigned[i] = True
        for j in range(i + 1, len(insights)):
            if assigned[j]:
                continue
            same_category = (
                insights[i].pain_point_category == insights[j].pain_point_category
            )
            if sim_matrix[i, j] >= similarity_threshold and same_category:
                group.append(j)
                assigned[j] = True
        clusters_raw.append(group)

    scored: list[PainPointCluster] = []
    for idx, indices in enumerate(clusters_raw, start=1):
        members = [insights[k] for k in indices]
        count = len(members)
        avg_sev = round(sum(m.severity_1_to_5 for m in members) / count, 2)
        recent_ratio = sum(1 for m in members if m.is_recent_2025_2026) / count
        recency_mult = round(1.0 + 0.5 * recent_ratio, 2)
        gap_score = round(count * avg_sev * recency_mult, 2)

        rep = max(members, key=lambda m: m.severity_1_to_5).one_line_complaint
        desired = list(dict.fromkeys(m.desired_experience for m in members))
        competitors = sorted({m.competitor_name for m in members})

        scored.append(
            PainPointCluster(
                cluster_id=idx,
                pain_point_category=members[0].pain_point_category.value,
                representative_complaint=rep,
                desired_experiences=desired,
                competitors_affected=competitors,
                mention_count=count,
                avg_severity=avg_sev,
                recency_multiplier=recency_mult,
                gap_score=gap_score,
            )
        )

    scored.sort(key=lambda c: (-c.gap_score, -c.mention_count, c.cluster_id))
    return scored


def reset_reviews_csv_header_only(csv_path: Path) -> None:
    """GDPR / § 44b UrhG cleanup: wipe verbatim reviews leaving only CSV headers."""
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    csv_path.write_text(",".join(CSV_COLUMNS) + "\n", encoding="utf-8")


def _synthesize_positioning_angles(
    profiles_by_id: dict[str, CompetitorProfile],
    clusters: list[PainPointCluster],
    client: OpenAI | None,
    model_id: str,
) -> PositioningAnglesPayload:
    if client is None:
        return PositioningAnglesPayload(
            top_3_angles=[
                "The Zero-Alcohol, Low-Phone 'Anti-Pag' Rite of Passage: Position directly against party-first maturita tours and creator-filmed trips with real-world presence and clear daily phone boundaries.",
                "Parent-Grade Structure + Local Grit (Picus Travel Backing): Pair established Italian tour-operator licensing and transparent all-in pricing with vetted local fieldwork in Morocco, Kenya, and New York.",
                "Strict 18-21 Post-Maturita Cohort: Eliminate the 18-39/18-40 age dilution of social travel operators so 18-year-olds bond exclusively with same-stage peers facing real-world discomfort together.",
            ],
            executive_summary=(
                "Across the profiled Italian competitors, operators cluster either around broad 18-40 social/creator trips "
                "or informal group travel without explicit zero-alcohol, minimal-phone, or 18-21 parent-trusted structure."
            ),
        )

    facts_summary = "\n".join(
        f"- {p.competitor_name} ({p.category_tier.value}): age={p.target_age_bracket}, "
        f"vibe={p.trip_style_and_vibe}, alcohol={p.alcohol_party_positioning}, "
        f"phone={p.digital_detox_or_phone_rules}, gaps={'; '.join(p.notable_gaps_for_18_21_rite_of_passage)}"
        for p in profiles_by_id.values()
    )
    voc_summary = (
        "\n".join(
            f"- [{c.pain_point_category}] score={c.gap_score} (n={c.mention_count}, sev={c.avg_severity}): "
            f"{c.representative_complaint} -> wanted: {c.desired_experiences[0]}"
            for c in clusters[:10]
        )
        or "No VoC complaint rows processed yet."
    )
    prompt = (
        "Venture Concept: Italian post-maturita (ages 18-21) zero-alcohol, minimal/managed-phone, hands-on local immersion "
        "rite-of-passage trips (Morocco, Kenya, New York) backed legally by Italian partner agency Picus Travel.\n"
        "Dual-Buyer Reality in Italy:\n"
        "- End Users (18-21 graduates): want real-world autonomy, challenge, and peer bonding without Pag/Corfu clubbing or tourist traps.\n"
        "- Economic Buyers (entrepreneurial/professional parents): fund structured safety, transparent pricing, vetted local contacts, and legal tour-operator accountability.\n\n"
        f"Competitor Facts:\n{facts_summary}\n\n"
        f"Scored VoC Pain Points:\n{voc_summary}\n\n"
        "Write an executive_summary and top_3_angles grounded strictly in these facts. "
        "Ban vague marketing buzzwords (no 'curated', 'seamless', 'unforgettable', 'holistic', 'transformative'). "
        "Make each positioning angle concrete, operational, and tied to Italy's 18-21 vs. parent buyer dynamic and Picus Travel backing."
    )
    return _call_structured_llm(
        client=client,
        model_id=model_id,
        system_prompt=(
            "You are a blunt strategic market-entry advisor for Italy. "
            "Use plain, concrete commercial language; cite only observed facts; avoid buzzwords."
        ),
        user_prompt=prompt,
        schema_cls=PositioningAnglesPayload,
    )


def render_white_space_matrix(
    config_competitors: list[dict[str, Any]],
    profiles_by_id: dict[str, CompetitorProfile],
    clusters: list[PainPointCluster],
    positioning: PositioningAnglesPayload,
    used_demo_examples: bool,
) -> str:
    """Render docs/final_white_space_matrix.md across all 7 competitors and VoC scores."""
    lines = [
        "# Final White Space & Gap Analysis Matrix",
        "",
        f"- **Generated:** {date.today().isoformat()}",
        "- **Target Venture:** Italian Post-Maturità Rite of Passage (18–21) | Zero Alcohol | Minimal/Managed Phone | Real-World Immersion (Morocco, Kenya, New York) | Picus Travel Legal Backing",
        f"- **VoC Input Basis:** {'Example template rows (`--demo-examples` preview)' if used_demo_examples else f'{sum(c.mention_count for c in clusters)} de-identified customer insights'}",
        "",
        "## 1. Seven-Competitor White Space Comparison",
        "",
        "| Competitor | Tier | Collection Status | Age Fit (18–21?) | Zero-Alcohol & Low-Phone Stance | Real-World Growth / Discomfort Fit | Parent Trust & Pricing Transparency |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]

    for comp in config_competitors:
        cid = comp["id"]
        prof = profiles_by_id.get(cid)
        if prof is None:
            lines.append(
                f"| **{comp['name']}** | `{comp['tier']}` | `NOT SCRAPED (TDM Opt-Out / HTTP 403)` | "
                "Pending manual notes | Pending manual notes | Pending manual notes | Pending manual notes |"
            )
            continue

        pr = prof.price_range_eur
        price_summary = (
            f"EUR {pr.min_eur}-{pr.max_eur}" if pr.min_eur and pr.max_eur else "Unstated on sampled pages"
        )
        trust = "; ".join(prof.parent_trust_and_safety_signals[:2]) or "Unstated"
        gaps = "; ".join(prof.notable_gaps_for_18_21_rite_of_passage[:2]) or "None flagged"
        lines.append(
            f"| **{prof.competitor_name}** | `{prof.category_tier.value}` | `{prof.collection_mode}` | "
            f"{prof.target_age_bracket} | Alcohol: {prof.alcohol_party_positioning} / Phone: {prof.digital_detox_or_phone_rules} | "
            f"{prof.trip_style_and_vibe} (Gaps: {gaps}) | {price_summary} — {trust} |"
        )

    lines.extend(
        [
            "",
            "## 2. Quantified VoC Pain-Point Gap Ranking (Python TF-IDF + Deterministic Scoring)",
            "",
            "Formula: `gap_score = mention_count * avg_severity * recency_multiplier` (`recency_multiplier = 1.0 + 0.5 * recent_2025_2026_ratio`).",
            "",
        ]
    )

    if clusters:
        lines.extend(
            [
                "| Rank | Pain-Point Category | Representative Complaint | Mentions | Avg Severity | Recency Mult. | Gap Score | Competitors Affected | Desired Experience |",
                "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
            ]
        )
        for rank, c in enumerate(clusters, start=1):
            lines.append(
                f"| {rank} | `{c.pain_point_category}` | {c.representative_complaint} | "
                f"{c.mention_count} | {c.avg_severity:.2f} | {c.recency_multiplier:.2f} | "
                f"**{c.gap_score:.2f}** | {', '.join(c.competitors_affected)} | {'; '.join(c.desired_experiences)} |"
            )
    else:
        lines.append("_No non-example complaint rows were present in `data/raw_reviews_input.csv`._")

    lines.extend(
        [
            "",
            "## 3. Strategic Synthesis & Top 3 Launch Positioning Angles",
            "",
            positioning.executive_summary,
            "",
        ]
    )
    for idx, angle in enumerate(positioning.top_3_angles, start=1):
        lines.append(f"{idx}. {angle}")
    lines.append("")
    return "\n".join(lines)


def run_step4_and_5(
    config_path: Path = DEFAULT_CONFIG_PATH,
    profiles_json: Path = DEFAULT_PROFILES_JSON,
    manual_yaml: Path = DEFAULT_MANUAL_YAML,
    reviews_csv: Path = DEFAULT_REVIEWS_CSV,
    voc_json: Path = DEFAULT_VOC_JSON,
    matrix_md: Path = DEFAULT_MATRIX_MD,
    base_url: str = DEFAULT_LLM_BASE_URL,
    api_key: str = DEFAULT_LLM_API_KEY,
    model_override: str | None = None,
    similarity_threshold: float = 0.16,
    demo_examples: bool = False,
    llm_client: OpenAI | None = None,
) -> tuple[list[AnonymizedReviewInsight], list[PainPointCluster]]:
    """Run local VoC extraction, TF-IDF clustering, cleanup, and White Space Matrix synthesis."""
    cfg = load_config(config_path)
    config_competitors = cfg["competitors"]

    profiles_by_id: dict[str, CompetitorProfile] = {}
    if profiles_json.exists():
        for item in json.loads(profiles_json.read_text(encoding="utf-8")):
            p = CompetitorProfile(**item)
            profiles_by_id[p.competitor_id] = p
    for mp in load_completed_manual_profiles(manual_yaml):
        profiles_by_id[mp.competitor_id] = mp

    rows, _ = load_and_scrub_reviews(reviews_csv, include_examples=demo_examples)

    active_model = model_override or "local-model"
    if llm_client is None:
        active_model = preflight_llm_server(base_url, model_override=model_override)
        llm_client = OpenAI(base_url=base_url, api_key=api_key)

    insights = [extract_voc_insight(row, client=llm_client, model_id=active_model) for row in rows]
    clusters = cluster_and_score_insights(insights, similarity_threshold=similarity_threshold)

    voc_json.parent.mkdir(parents=True, exist_ok=True)
    voc_payload = {
        "generated_date": date.today().isoformat(),
        "used_demo_examples": demo_examples,
        "insight_count": len(insights),
        "insights": [i.model_dump(mode="json") for i in insights],
        "clusters": [asdict(c) for c in clusters],
    }
    voc_json.write_text(json.dumps(voc_payload, indent=2), encoding="utf-8")

    positioning = _synthesize_positioning_angles(
        profiles_by_id=profiles_by_id,
        clusters=clusters,
        client=llm_client,
        model_id=active_model,
    )

    matrix_md.parent.mkdir(parents=True, exist_ok=True)
    matrix_md.write_text(
        render_white_space_matrix(
            config_competitors=config_competitors,
            profiles_by_id=profiles_by_id,
            clusters=clusters,
            positioning=positioning,
            used_demo_examples=demo_examples,
        ),
        encoding="utf-8",
    )

    # GDPR / § 44b UrhG cleanup: wipe raw review rows only after real extraction succeeds
    has_real_rows = any(not r["is_example"] for r in rows)
    if has_real_rows and not demo_examples:
        reset_reviews_csv_header_only(reviews_csv)

    return insights, clusters


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Steps 4 & 5: Local LM Studio VoC analysis & White Space Matrix."
    )
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    parser.add_argument("--profiles-json", type=Path, default=DEFAULT_PROFILES_JSON)
    parser.add_argument("--manual-yaml", type=Path, default=DEFAULT_MANUAL_YAML)
    parser.add_argument("--reviews-csv", type=Path, default=DEFAULT_REVIEWS_CSV)
    parser.add_argument("--voc-json", type=Path, default=DEFAULT_VOC_JSON)
    parser.add_argument("--matrix-md", type=Path, default=DEFAULT_MATRIX_MD)
    parser.add_argument("--fact-sheet-md", type=Path, default=DEFAULT_FACT_SHEET_MD)
    parser.add_argument(
        "--base-url",
        default=os.environ.get("LMSTUDIO_BASE_URL", DEFAULT_LLM_BASE_URL),
    )
    parser.add_argument(
        "--api-key",
        default=os.environ.get("LMSTUDIO_API_KEY", DEFAULT_LLM_API_KEY),
    )
    parser.add_argument("--model", default=os.environ.get("LMSTUDIO_MODEL"))
    parser.add_argument(
        "--similarity-threshold",
        type=float,
        default=0.16,
        help="Cosine similarity threshold for TF-IDF complaint clustering (default: 0.16).",
    )
    parser.add_argument(
        "--demo-examples",
        action="store_true",
        help="Process EXAMPLE_ROW rows as a preview without deleting the template CSV.",
    )
    args = parser.parse_args()

    try:
        insights, clusters = run_step4_and_5(
            config_path=args.config,
            profiles_json=args.profiles_json,
            manual_yaml=args.manual_yaml,
            reviews_csv=args.reviews_csv,
            voc_json=args.voc_json,
            matrix_md=args.matrix_md,
            base_url=args.base_url,
            api_key=args.api_key,
            model_override=args.model,
            similarity_threshold=args.similarity_threshold,
            demo_examples=args.demo_examples,
        )
    except RuntimeError as exc:
        print(f"ERROR: {exc}")
        return 1

    print(
        f"Extracted {len(insights)} insights into {len(clusters)} scored clusters. "
        f"Report written to {args.matrix_md}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
