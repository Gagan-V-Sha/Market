"""Step 6: Generate Italian Dual-Buyer Launch Validation Kit via LM Studio.

Reads docs/competitor_fact_sheet.md and docs/final_white_space_matrix.md and
generates docs/launch_validation_kit.md in natural, peer-credible Italian (with
brief English section headers) covering:
1. Student Landing Page & IG/TikTok Hook Copy (18-21 Post-Maturita, Morocco/Kenya pilot)
2. Parent Trust & Safety Dossier Outline (Picus Travel backing, transparent pricing)
3. 10-Question Discovery Interview Script (5 maturandi + 5 parents)
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import date
from pathlib import Path

from openai import OpenAI
from pydantic import BaseModel, ConfigDict, Field

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from scripts.step2_collect_and_extract import (
    DEFAULT_FACT_SHEET_MD,
    DEFAULT_LLM_API_KEY,
    DEFAULT_LLM_BASE_URL,
    preflight_llm_server,
)
from scripts.step4_analyze_voc_and_gaps import DEFAULT_MATRIX_MD, _call_structured_llm

DEFAULT_KIT_MD = Path("docs/launch_validation_kit.md")


class LaunchValidationKitPayload(BaseModel):
    """Structured Italian launch validation copy and interview kit."""

    model_config = ConfigDict(extra="forbid")

    student_landing_headline: str = Field(
        ...,
        min_length=10,
        max_length=160,
        description="Punchy Italian headline for 18-21 maturandi mentioning Morocco/Kenya post-maturita challenge.",
    )
    student_landing_subheadline: str = Field(
        ...,
        min_length=20,
        max_length=350,
        description="Italian subheadline contrasting real fieldwork & local contact against Pag/Corfu party traps.",
    )
    student_value_props_italian: list[str] = Field(
        ...,
        min_length=3,
        max_length=5,
        description="3-5 concrete Italian bullet points (zero alcohol, low phone, hands-on work, 18-21 peer group).",
    )
    student_social_hooks_ig_tiktok: list[str] = Field(
        ...,
        min_length=3,
        max_length=5,
        description="3-4 spoken-word TikTok/IG opening hooks (complete sentences, NO hashtag lists).",
    )
    parent_dossier_title: str = Field(
        ...,
        min_length=10,
        max_length=180,
        description="Clear Italian dossier title referencing Picus Travel tour operator backing.",
    )
    parent_trust_pillars_italian: list[str] = Field(
        ...,
        min_length=4,
        max_length=6,
        description="4-6 concrete Italian trust pillars (Picus Travel contracts/insurance, vetted local contacts, 24/7 safety, transparent all-in pricing without cassa comune).",
    )
    maturandi_interview_questions: list[str] = Field(
        ...,
        min_length=5,
        max_length=5,
        description="Exactly 5 discovery questions addressed to an 18-21 student (informal 'tu', NEVER mention 'tuo figlio'), covering Morocco vs Kenya, zero alcohol/low phone, Pag/social trips, and budget.",
    )
    parent_interview_questions: list[str] = Field(
        ...,
        min_length=5,
        max_length=5,
        description="Exactly 5 discovery questions addressed to a parent (formal 'Lei', about 'suo figlio/sua figlia'), covering safety, Picus Travel trust, budget tolerance, and booking objections.",
    )


_KIT_SYSTEM_PROMPT = """Sei un copywriter senior e product strategist italiano. Scrivi TUTTO in italiano grammaticalmente impeccabile, naturale e concreto.

Target duale:
1. Studenti 18-21 post-maturita (usa il 'tu' informale, tono diretto da pari, zero retorica scolastica):
   - Pilota in Marocco o Kenya: zero alcol, telefono ridotto/gestito, lavoro pratico sul campo, contatto diretto con comunità locali, sfide reali fuori dalla comfort zone (alternativa netta a Pag, Corfù o ai viaggi di gruppo da creator).
   - Gli hook IG/TikTok devono essere frasi parlate da video (es. "Dopo la maturità hai due scelte..."), SENZA liste di hashtag.
   - Le 5 domande per maturandi devono rivolgersi SOLO allo studente (MAI chiedere 'i tuoi figli' o 'tuo figlio'!). Devono testare preferenza Marocco vs Kenya, reazione a zero alcol/telefono ridotto, sensibilità al prezzo e motivi per evitare Pag/viaggi creator.
2. Genitori imprenditori/professionisti (usa il 'Lei' formale, tono serio e trasparente):
   - Metti al centro la copertura tecnica/legale di Picus Travel (agenzia partner italiana: contratto di pacchetto turistico, assicurazione medico-bagaglio/annullamento, biglietteria), referenti locali verificati, protocolli emergenza 24/7 e prezzo trasparente senza sorprese o cassa comune.
   - Le 5 domande per genitori devono testare fiducia verso Picus Travel, budget accettabile rispetto a una vacanza al mare e principali obiezioni alla prenotazione."""


def generate_validation_kit(
    fact_sheet_md: Path = DEFAULT_FACT_SHEET_MD,
    matrix_md: Path = DEFAULT_MATRIX_MD,
    output_md: Path = DEFAULT_KIT_MD,
    base_url: str = DEFAULT_LLM_BASE_URL,
    api_key: str = DEFAULT_LLM_API_KEY,
    model_override: str | None = None,
    llm_client: OpenAI | None = None,
) -> LaunchValidationKitPayload:
    """Generate docs/launch_validation_kit.md from competitor fact sheet and gap matrix."""
    fact_text = fact_sheet_md.read_text(encoding="utf-8") if fact_sheet_md.exists() else ""
    matrix_text = matrix_md.read_text(encoding="utf-8") if matrix_md.exists() else ""

    active_model = model_override or "local-model"
    if llm_client is None:
        active_model = preflight_llm_server(base_url, model_override=model_override)
        llm_client = OpenAI(base_url=base_url, api_key=api_key)

    user_prompt = (
        "Basandoti ESCLUSIVAMENTE sul posizionamento competitivo e sui gap emersi qui sotto, "
        "genera il Launch Validation Kit bilingue (intestazioni brevi in inglese, tutto il copy in italiano naturale).\n\n"
        f"=== COMPETITOR FACT SHEET ===\n{fact_text[:7000]}\n\n"
        f"=== WHITE SPACE MATRIX & VOC ===\n{matrix_text[:7000]}\n"
    )

    payload: LaunchValidationKitPayload = _call_structured_llm(
        client=llm_client,
        model_id=active_model,
        system_prompt=_KIT_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        schema_cls=LaunchValidationKitPayload,
    )

    rendered = render_validation_kit_markdown(payload)
    output_md.parent.mkdir(parents=True, exist_ok=True)
    output_md.write_text(rendered, encoding="utf-8")
    return payload


def render_validation_kit_markdown(payload: LaunchValidationKitPayload) -> str:
    """Format LaunchValidationKitPayload into docs/launch_validation_kit.md."""
    lines = [
        "# Launch Validation Kit — Post-Maturità 18–21 (Morocco & Kenya Pilot)",
        "",
        f"- **Generated:** {date.today().isoformat()}",
        "- **Legal / Technical Backing:** Picus Travel (Italian Partner Tour Operator)",
        "",
        "## 1. Student Landing Page & IG/TikTok Hook Copy (Target: 18–21 Post-Maturità)",
        "",
        f"### {payload.student_landing_headline}",
        "",
        f"> {payload.student_landing_subheadline}",
        "",
        "**Core Value Propositions (Italian):**",
    ]
    lines.extend(f"- {vp}" for vp in payload.student_value_props_italian)
    lines.extend(["", "**IG / TikTok Hooks (Italian):**"])
    lines.extend(f"- \"{hook}\"" for hook in payload.student_social_hooks_ig_tiktok)

    lines.extend(
        [
            "",
            "## 2. Parent Trust & Safety Dossier Outline (Target: Entrepreneurial / Professional Parents)",
            "",
            f"### {payload.parent_dossier_title}",
            "",
        ]
    )
    lines.extend(f"- {pillar}" for pillar in payload.parent_trust_pillars_italian)

    lines.extend(
        [
            "",
            "## 3. 10-Question Discovery Interview Script",
            "",
            "### Part A: 5 Questions for High School Seniors (*Maturandi* 18–21)",
        ]
    )
    lines.extend(f"{i}. {q}" for i, q in enumerate(payload.maturandi_interview_questions, start=1))

    lines.extend(["", "### Part B: 5 Questions for Parents (*Genitori*)"])
    lines.extend(f"{i}. {q}" for i, q in enumerate(payload.parent_interview_questions, start=1))
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate Italian dual-buyer launch validation kit via LM Studio."
    )
    parser.add_argument("--fact-sheet-md", type=Path, default=DEFAULT_FACT_SHEET_MD)
    parser.add_argument("--matrix-md", type=Path, default=DEFAULT_MATRIX_MD)
    parser.add_argument("--output-md", type=Path, default=DEFAULT_KIT_MD)
    parser.add_argument(
        "--base-url",
        default=os.environ.get("LMSTUDIO_BASE_URL", DEFAULT_LLM_BASE_URL),
    )
    parser.add_argument(
        "--api-key",
        default=os.environ.get("LMSTUDIO_API_KEY", DEFAULT_LLM_API_KEY),
    )
    parser.add_argument("--model", default=os.environ.get("LMSTUDIO_MODEL"))
    args = parser.parse_args()

    try:
        generate_validation_kit(
            fact_sheet_md=args.fact_sheet_md,
            matrix_md=args.matrix_md,
            output_md=args.output_md,
            base_url=args.base_url,
            api_key=args.api_key,
            model_override=args.model,
        )
    except RuntimeError as exc:
        print(f"ERROR: {exc}")
        return 1

    print(f"Generated dual-buyer validation kit at {args.output_md}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
