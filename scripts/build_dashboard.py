"""Generate self-contained, layman-friendly bilingual (EN/IT) HTML dashboard.

Reads validated de-identified outputs (competitor_profiles.json, manual_notes.yaml,
voc_insights.json, final_white_space_matrix.md, launch_validation_kit.md,
strategic_recommendations.md), strips PII, removes specific destination names in
favor of general destination phrasing, avoids technical/legal jargon, and embeds
everything into dashboard/index.html for offline/file:// use.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from schemas.models import CompetitorProfile, strip_inline_pii
from scripts.generate_validation_kit import DEFAULT_KIT_MD
from scripts.step2_collect_and_extract import (
    DEFAULT_MANUAL_YAML,
    DEFAULT_PROFILES_JSON,
    load_completed_manual_profiles,
)
from scripts.step4_analyze_voc_and_gaps import DEFAULT_MATRIX_MD, DEFAULT_VOC_JSON

DEFAULT_STRATEGY_MD = Path("docs/strategic_recommendations.md")
DEFAULT_DASHBOARD_HTML = Path("dashboard/index.html")

_TIER_LABELS: dict[str, dict[str, str]] = {
    "en": {
        "direct_youth_maturita": "Youth & Post-High School",
        "social_adventure_group": "Social Group Tours",
        "formative_nature_volunteer": "Nature & Learning Trips",
    },
    "it": {
        "direct_youth_maturita": "Viaggi Giovani e Maturita",
        "social_adventure_group": "Viaggi di Gruppo Social",
        "formative_nature_volunteer": "Natura e Formazione",
    },
}
_SOURCE_LABELS: dict[str, dict[str, str]] = {
    "en": {
        "automated_pass": "From Their Website",
        "manual_summary_seeded": "Public Market Info",
        "manual_observation": "Manual Review",
    },
    "it": {
        "automated_pass": "Dal Sito Ufficiale",
        "manual_summary_seeded": "Dati Pubblici di Mercato",
        "manual_observation": "Verifica Manuale",
    },
}
_CATEGORY_LABELS: dict[str, dict[str, str]] = {
    "en": {
        "pricing_hidden_costs": "Surprise Extra Costs",
        "party_alcohol_mismatch": "Too Much Partying",
        "superficial_tourist_trap": "Too Touristy / Cramped",
        "safety_or_organization_gap": "Safety & Poor Planning",
        "coordinator_dependency": "Weak Trip Leader",
        "other": "Other Complaint",
    },
    "it": {
        "pricing_hidden_costs": "Costi Nascosti e Extra",
        "party_alcohol_mismatch": "Troppe Feste e Alcol",
        "superficial_tourist_trap": "Troppo Turistico / Scomodo",
        "safety_or_organization_gap": "Sicurezza e Disorganizzazione",
        "coordinator_dependency": "Problemi con Coordinatore",
        "other": "Altro Problema",
    },
}

# Spaced non-overlapping coordinates (x: 0-100, y: 0-100) + label placement
# dx, dy, anchor control SVG label position cleanly without colliding
_POSITIONING_LAYOUT: dict[str, dict[str, Any]] = {
    "wehavefun": {"x": 14, "y": 22, "dx": 0, "dy": -12, "anchor": "middle"},
    "utravel": {"x": 32, "y": 28, "dx": 0, "dy": 18, "anchor": "middle"},
    "weroad": {"x": 24, "y": 46, "dx": 0, "dy": -12, "anchor": "middle"},
    "vibemakers": {"x": 49, "y": 20, "dx": 0, "dy": 18, "anchor": "middle"},
    "sivola": {"x": 57, "y": 44, "dx": 0, "dy": -12, "anchor": "middle"},
    "avventure_nel_mondo": {"x": 78, "y": 30, "dx": 0, "dy": 18, "anchor": "middle"},
    "wwf_travel_young": {"x": 62, "y": 72, "dx": 0, "dy": 18, "anchor": "middle"},
}

_EMAIL_CHECK_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_HANDLE_CHECK_RE = re.compile(r"(?<!\w)@[A-Za-z0-9_.]{2,}")


def _generalize_destinations(text: str, lang: str = "en") -> str:
    """Replace Morocco/Kenya/New York mentions with general destination wording."""
    if lang == "it":
        subs = (
            (r"\bin\s+Marocco\s+o\s+Kenya\b", "nelle nostre destinazioni"),
            (r"\btra\s+un\s+viaggio\s+in\s+Marocco\s+e\s+uno\s+in\s+Kenya\b", "tra le nostre diverse destinazioni"),
            (r"\bMarocco,\s*Kenya\s*(?:o|e)\s*New York\b", "destinazioni internazionali selezionate"),
            (r"\b(?:Marocco|Kenya|New York|Morocco)\b", "le nostre destinazioni"),
            (r"#KenyaMarocco", "#ViaggiVeri"),
        )
    else:
        subs = (
            (r"\bsuch as Morocco,\s*Kenya,\s*or New York\b", "across our international destinations"),
            (r"\bin Morocco,\s*Kenya,\s*(?:or|and) New York\b", "in our target destinations"),
            (r"\bMorocco,\s*Kenya,\s*(?:or|and) New York\b", "target destinations"),
            (r"\bMorocco\s*(?:or|and)\s*Kenya\b", "our target destinations"),
            (r"\b(?:Morocco|Kenya|New York|Marocco)\b", "our target destinations"),
            (r"#KenyaMarocco", "#RealTravel"),
        )
    out = text
    for pat, repl in subs:
        out = re.sub(pat, repl, out, flags=re.IGNORECASE)
    return out


def _clean_layman_text(text: str, lang: str = "en") -> str:
    """Replace technical placeholders and specific city/country names with plain text."""
    out = strip_inline_pii(text, strip_urls=True)
    if lang == "it":
        replacements = (
            ("Not explicitly specified in sampled pages.", "Non indicato sul loro sito"),
            ("Not explicitly specified in sampled pages", "Non indicato sul loro sito"),
            ("No mention of zero-alcohol or low-phone policies", "Nessuna regola su alcol o telefono"),
            ("Cassa comune", "Cassa comune (soldi extra raccolti sul posto)"),
            ("cassa comune", "cassa comune (soldi extra raccolti sul posto)"),
        )
    else:
        replacements = (
            ("Not explicitly specified in sampled pages.", "Not mentioned on their website"),
            ("Not explicitly specified in sampled pages", "Not mentioned on their website"),
            ("No mention of zero-alcohol or low-phone policies", "No alcohol-free or phone-limit rules"),
            ("cassa comune", "shared on-trip cash pot"),
            ("Cassa Comune", "Shared on-trip cash pot"),
            ("Cassa comune", "Shared on-trip cash pot"),
        )
    for old, new in replacements:
        out = out.replace(old, new)
    return _generalize_destinations(out, lang=lang)


def _load_all_profiles(
    profiles_json: Path,
    manual_yaml: Path,
) -> list[CompetitorProfile]:
    by_id: dict[str, CompetitorProfile] = {}
    if profiles_json.exists():
        raw_list = json.loads(profiles_json.read_text(encoding="utf-8"))
        for item in raw_list:
            prof = CompetitorProfile(**item)
            by_id[prof.competitor_id] = prof
    for mp in load_completed_manual_profiles(manual_yaml):
        by_id[mp.competitor_id] = mp
    return list(by_id.values())


def _format_price_display(profile: CompetitorProfile, lang: str = "en") -> str:
    pr = profile.price_range_eur
    if pr.min_eur is not None and pr.max_eur is not None:
        base = f"€{pr.min_eur:,} – €{pr.max_eur:,}"
    elif pr.min_eur is not None:
        base = f"{'Da' if lang == 'it' else 'From'} €{pr.min_eur:,}"
    else:
        base = "Prezzo non pubblico online" if lang == "it" else "Price not shown publicly"
    if pr.typical_duration_days:
        unit = "giorni" if lang == "it" else "days"
        base += f" ({pr.typical_duration_days} {unit})"
    if pr.cassa_comune_eur_estimate is not None:
        label = "cassa extra stimata" if lang == "it" else "est. extra cash pot"
        base += f" + ~€{pr.cassa_comune_eur_estimate} {label}"
    return base


def _parse_validation_kit(kit_md: Path) -> dict[str, Any]:
    """Parse Italian kit and provide clean English equivalents so both EN and IT tabs work."""
    empty_side = {
        "student_headline": "",
        "student_subheadline": "",
        "student_value_props": [],
        "student_hooks": [],
        "parent_title": "",
        "parent_pillars": [],
        "maturandi_questions": [],
        "parent_questions": [],
    }
    if not kit_md.exists():
        return {"present": False, "en": empty_side, "it": empty_side}

    text = strip_inline_pii(kit_md.read_text(encoding="utf-8"), strip_urls=True)
    it_side: dict[str, Any] = {
        "student_headline": "",
        "student_subheadline": "",
        "student_value_props": [],
        "student_hooks": [],
        "parent_title": "",
        "parent_pillars": [],
        "maturandi_questions": [],
        "parent_questions": [],
    }
    mode = ""
    subsection = ""

    for raw_line in text.splitlines():
        line = _generalize_destinations(raw_line.strip(), "it")
        if not line:
            continue
        if line.startswith("## 1."):
            mode = "student"
            subsection = ""
        elif line.startswith("## 2."):
            mode = "parent"
            subsection = ""
        elif line.startswith("## 3."):
            mode = "interviews"
            subsection = ""
        elif mode == "student":
            if line.startswith("### "):
                it_side["student_headline"] = line[4:].strip()
            elif line.startswith("> "):
                it_side["student_subheadline"] = line[2:].strip()
            elif line.startswith("**Core Value Propositions"):
                subsection = "vp"
            elif line.startswith("**IG / TikTok Hooks"):
                subsection = "hooks"
            elif line.startswith("- ") and subsection == "vp":
                it_side["student_value_props"].append(line[2:].strip())
            elif line.startswith("- ") and subsection == "hooks":
                it_side["student_hooks"].append(line[2:].strip().strip('"'))
        elif mode == "parent":
            if line.startswith("### "):
                it_side["parent_title"] = line[4:].strip()
            elif line.startswith("- "):
                it_side["parent_pillars"].append(line[2:].strip())
        elif mode == "interviews":
            if line.startswith("### Part A:"):
                subsection = "maturandi"
            elif line.startswith("### Part B:"):
                subsection = "parents"
            else:
                q_match = re.match(r"^\d+\.\s+(.+)$", line)
                if q_match:
                    if subsection == "maturandi":
                        it_side["maturandi_questions"].append(q_match.group(1).strip())
                    elif subsection == "parents":
                        it_side["parent_questions"].append(q_match.group(1).strip())

    # Full English version of Tab 4 (so switching website to EN puts Page 4 100% in English)
    en_side = {
        "student_headline": "After high school, you have two choices...",
        "student_subheadline": (
            "Pilot trip in our target destinations: zero alcohol, less phone time, hands-on local work, "
            "direct contact with local communities, and real challenges outside your comfort zone."
        ),
        "student_value_props": [
            "An alcohol-free, low-phone trip where you actually learn and grow in the real world.",
            "Connect directly with local communities to understand how people live there.",
            "Push outside your comfort zone with practical challenges that stay with you.",
            "Structured for safety, yet built to give 18–21s real independence.",
            "Travel with a licensed Italian partner agency handling contracts and operations.",
        ],
        "student_hooks": [
            "Your post-graduation summer shouldn't look like everyone else's Instagram reel.",
            "Step outside your comfort zone. Zero alcohol, real places, real people.",
            "Meet local communities and learn by doing—not from behind a bus window.",
            "Challenge yourself without party pressure or nonstop phone scrolling.",
            "Licensed Italian tour-operator partner: real adventure backed by transparent safety and contracts.",
        ],
        "parent_title": "Why Parents Trust Our Licensed Travel Partner",
        "parent_pillars": [
            "Full legal and technical coverage: official package contract plus medical, baggage, and cancellation insurance.",
            "Vetted local hosts and guides supporting every step of the trip on the ground.",
            "24/7 emergency protocols so safety is monitored day and night.",
            "One clear upfront price with zero surprises: no extra shared cash pots on the trip.",
            "A licensed Italian tour operator handles contracts, flights, and insurance for your child's journey.",
        ],
        "maturandi_questions": [
            "Which destination style excites you most right after high school, and why?",
            "How do you feel about an alcohol-free, low-phone trip compared to a standard party holiday?",
            "How important is having one clear upfront price instead of paying extra cash during the trip?",
            "What would make a trip organizer feel trustworthy and safe to both you and your parents?",
            "Why would you choose a hands-on challenge trip with a licensed agency over a classic beach vacation?",
        ],
        "parent_questions": [
            "What are your biggest concerns before approving a post-high-school trip abroad for your child?",
            "How do you feel about one fixed all-in price (zero extra on-site cash pots) backed by an Italian agency?",
            "How reassuring is 24/7 emergency support and a brief evening check-in update?",
            "Would clear rules around zero alcohol and daytime phone limits make you more likely to say yes?",
            "What budget feels fair for a structured 8–10 day growth trip with legal insurance included?",
        ],
    }

    return {"present": True, "en": en_side, "it": it_side}


def _build_layman_blueprint(strategy_md: Path) -> dict[str, Any]:
    """Provide 100% English and 100% Italian action-plan cards (destination-agnostic)."""
    if not strategy_md.exists():
        return {"present": False}
    return {
        "present": True,
        "en": {
            "evidence_title": "What the Market Research Proved (In Simple Terms)",
            "evidence": [
                "No one owns the 18–21 sweet spot abroad: Party operators focus on clubs in Greece/Croatia, while social operators mix 18-year-olds with 30–39-year-olds and offer no alcohol-free or low-phone rules.",
                "WWF Travel proves Italian parents pay for structured 18–21 no-phone trips, but WWF stays mostly inside Italian nature camps rather than international real-world trips.",
                "Travelers' #1 complaint is surprise extra money: Most review frustrations come from hidden on-trip cash pots, separate flights, poor last-minute hotels, and untrained trip leaders.",
                "Young people want a break from screens—not a prison: Over 90% of young travelers like daytime offline breaks, as long as they still have a short window in the evening to message family.",
            ],
            "recs": [
                {
                    "title": "1. Daytime Phone-Free + 20-Minute Evening Check-In",
                    "points": [
                        "Don't confiscate phones for 10 days—teens hate feeling policed and parents get anxious.",
                        "Keep phones locked in a pouch during daytime activities, then open a 20–30 minute evening window to call home.",
                        "Provide a group photographer or disposable film cameras so teens still get great memories without staring at screens.",
                    ],
                },
                {
                    "title": "2. One Upfront Price — Zero Surprise Cash Pots",
                    "points": [
                        "Include everything in one clear Euro price: group flights, stays, daily meals, local transport, guides, and travel insurance.",
                        "Turn competitors' biggest complaint (unexpected extra fees on site) into your clearest promise for parents.",
                    ],
                },
                {
                    "title": "3. Real Local Projects — Not Fake Charity or a School Trip",
                    "points": [
                        "Avoid 'building walls' charity tourism, which young adults and educated parents see through.",
                        "Let 18–21s shadow and help local artisans, cooperatives, or conservation teams, plus take on real-world challenges like navigating local markets.",
                        "Replace clubbing with alcohol-free evening rituals (local tea ceremonies, campfires, honest group talks).",
                    ],
                },
                {
                    "title": "4. Pick One Accessible Pilot Destination First, Then Expand",
                    "points": [
                        "Start with one well-connected medium-haul destination (~€1,350–€1,550 all-in for 9–10 days) that fits July/August summer temperatures.",
                        "Add a higher-budget long-haul wildlife/field destination (~€2,500–€2,900+) as a second premium option once operations are proven.",
                        "Keep every destination focused on hands-on local immersion rather than generic sightseeing.",
                    ],
                },
                {
                    "title": "5. Two Trained Leaders + Licensed Agency Safety Net",
                    "points": [
                        "Keep groups small (12–14 people, strictly ages 18–21) with 1 trained Italian group leader AND 1 trusted local host.",
                        "Give parents a full legal/insurance pack from our partner agency, a 20-minute Q&A call before paying, installment options, and a daily evening status update.",
                    ],
                },
            ],
            "pilot_title": "Your Simple 60-Day Action Plan (Before Spending Big Money)",
            "pilot": [
                "Talk to 15 real families (8 high school seniors + 7 parents) via short discovery interviews to test price comfort (~€1,450 vs. ~€2,600) and the daytime phone rule.",
                "Lock one rock-solid all-inclusive cost sheet with our partner travel agency and one vetted local ground partner (zero extra cash pots).",
                "Find 10–14 founding travelers through school ambassadors in Milan, Rome, Turin, or Bologna for a single pilot departure.",
            ],
        },
        "it": {
            "evidence_title": "Cosa Ha Dimostrato la Ricerca (In Parole Semplici)",
            "evidence": [
                "Nessuno copre davvero i 18–21 anni all'estero: chi fa viaggi maturità vende solo discoteche, mentre chi fa viaggi di gruppo mescola 18enni e 35enni senza regole su alcol o telefono.",
                "WWF Travel dimostra che i genitori italiani pagano volentieri per campi 18–21 senza telefono, ma resta quasi solo in campi natura in Italia.",
                "La lamentela numero 1 dei clienti sono i costi extra a sorpresa: soldi extra sul posto, voli esclusi, hotel scadenti svelati tardi e coordinatori improvvisati.",
                "I ragazzi vogliono staccare dal telefono, ma non sentirsi in prigione: oltre il 90% apprezza giornate offline se la sera ha 20 minuti per sentire casa.",
            ],
            "recs": [
                {
                    "title": "1. Telefono Spento di Giorno + 20 Minuti la Sera",
                    "points": [
                        "Niente sequestro totale per 10 giorni: spaventa i genitori e fa sentire i ragazzi trattati da bambini.",
                        "Custodia del telefono durante le attività diurne, con finestra libera la sera per chiamare casa.",
                        "Un fotografo di gruppo o macchinette usa-e-getta per avere bei ricordi senza stare sempre sui social.",
                    ],
                },
                {
                    "title": "2. Un Solo Prezzo Tutto-Chiaro (Zero Spese Extra sul Posto)",
                    "points": [
                        "Includi tutto in un'unica cifra: volo di gruppo, alloggi, pasti principali, trasporti, guide e assicurazioni complete.",
                        "Trasforma il peggior difetto dei concorrenti (spese impreviste sul posto) nella tua garanzia più forte.",
                    ],
                },
                {
                    "title": "3. Lavoro Vero sul Campo — Non Gita Scolastica né Finto Volontariato",
                    "points": [
                        "Niente finto volontariato improvvisato: i 18enni svegli e i genitori lo riconoscono subito.",
                        "Affiancamento pratico a cooperative, artigiani o progetti locali, più piccole sfide reali (gestire budget e spostamenti in autonomia).",
                        "Niente discoteche o alcol: serate con tradizioni locali, fuoco, cucina condivisa e confronti veri in gruppo.",
                    ],
                },
                {
                    "title": "4. Parti da Una Prima Destinazione Accessibile, Poi Espandi",
                    "points": [
                        "Inizia con una destinazione di medio raggio facile da raggiungere (~€1.350–€1.550 tutto incluso per 9–10 giorni) e adatta al clima estivo di luglio/agosto.",
                        "Aggiungi una seconda opzione premium di lungo raggio (~€2.500–€2.900+) per famiglie con budget più alto una volta testato il formato.",
                        "Mantieni ogni itinerario focalizzato sull'immersione locale reale, mai sul turismo standard.",
                    ],
                },
                {
                    "title": "5. Doppia Guida Esperta + Garanzia Legale Tour Operator",
                    "points": [
                        "Gruppi piccoli (12–14 ragazzi, solo 18–21 anni) con 1 facilitatore italiano formato e 1 referente locale fidato.",
                        "Dai ai genitori il fascicolo legale/assicurativo dell'agenzia partner, una videochiamata di 20 minuti prima di prenotare, pagamento a rate e un messaggio serale di aggiornamento.",
                    ],
                },
            ],
            "pilot_title": "Piano Semplice per i Prossimi 60 Giorni (Senza Rischiare Capitali)",
            "pilot": [
                "Fai 15 brevi chiacchierate (8 maturandi + 7 genitori) per testare la fascia di prezzo (~€1.450 vs. ~€2.600) e la regola sul telefono.",
                "Chiudi con l'agenzia partner un pacchetto a prezzo fisso tutto-incluso con un referente locale verificato (zero costi nascosti).",
                "Raccogli i primi 10–14 partecipanti tramite ambassador nelle scuole superiori di Milano, Roma, Torino o Bologna per una prima partenza pilota.",
            ],
        },
    }


def build_dashboard_payload(
    profiles_json: Path = DEFAULT_PROFILES_JSON,
    manual_yaml: Path = DEFAULT_MANUAL_YAML,
    voc_json: Path = DEFAULT_VOC_JSON,
    matrix_md: Path = DEFAULT_MATRIX_MD,
    kit_md: Path = DEFAULT_KIT_MD,
    strategy_md: Path = DEFAULT_STRATEGY_MD,
) -> dict[str, Any]:
    """Assemble de-identified layman-friendly JSON payload for dashboard/index.html."""
    profiles = _load_all_profiles(profiles_json, manual_yaml)

    competitors_data: list[dict[str, Any]] = []
    for p in profiles:
        layout = _POSITIONING_LAYOUT.get(
            p.competitor_id, {"x": 50, "y": 50, "dx": 0, "dy": -12, "anchor": "middle"}
        )
        competitors_data.append(
            {
                "id": p.competitor_id,
                "name": p.competitor_name,
                "tier_key": p.category_tier.value,
                "tier_label_en": _TIER_LABELS["en"].get(p.category_tier.value, "Group Travel"),
                "tier_label_it": _TIER_LABELS["it"].get(p.category_tier.value, "Viaggi di Gruppo"),
                "source_label_en": _SOURCE_LABELS["en"].get(p.collection_mode, "Market Profile"),
                "source_label_it": _SOURCE_LABELS["it"].get(p.collection_mode, "Profilo di Mercato"),
                "base_url": str(p.base_url),
                "target_age": p.target_age_bracket,
                "trip_style": _clean_layman_text(p.trip_style_and_vibe, "en"),
                "price_display_en": _format_price_display(p, "en"),
                "price_display_it": _format_price_display(p, "it"),
                "hidden_costs": [_clean_layman_text(x, "en") for x in p.hidden_or_extra_costs],
                "alcohol_stance": _clean_layman_text(p.alcohol_party_positioning, "en"),
                "phone_rules": _clean_layman_text(p.digital_detox_or_phone_rules, "en"),
                "parent_trust": [_clean_layman_text(x, "en") for x in p.parent_trust_and_safety_signals],
                "gaps": [_clean_layman_text(x, "en") for x in p.notable_gaps_for_18_21_rite_of_passage],
                "layout": layout,
            }
        )

    voc_clusters: list[dict[str, Any]] = []
    voc_meta = {"generated_date": date.today().isoformat(), "insight_count": 0}
    if voc_json.exists():
        raw_voc = json.loads(voc_json.read_text(encoding="utf-8"))
        voc_meta["generated_date"] = str(raw_voc.get("generated_date", date.today().isoformat()))
        voc_meta["insight_count"] = int(raw_voc.get("insight_count", 0))
        for cl in raw_voc.get("clusters") or []:
            cat = str(cl.get("pain_point_category", "other"))
            voc_clusters.append(
                {
                    "category_label_en": _CATEGORY_LABELS["en"].get(cat, cat),
                    "category_label_it": _CATEGORY_LABELS["it"].get(cat, cat),
                    "complaint": _clean_layman_text(str(cl.get("representative_complaint", "")), "en"),
                    "desired_experiences": [
                        _clean_layman_text(str(d), "en")
                        for d in (cl.get("desired_experiences") or [])
                    ],
                    "competitors": list(cl.get("competitors_affected") or []),
                    "mention_count": int(cl.get("mention_count", 0)),
                    "avg_severity": float(cl.get("avg_severity", 0.0)),
                    "recency_multiplier": float(cl.get("recency_multiplier", 1.0)),
                    "gap_score": float(cl.get("gap_score", 0.0)),
                }
            )

    blueprint_data = _build_layman_blueprint(strategy_md)

    return {
        "generated_date": date.today().isoformat(),
        "competitor_count": len(competitors_data),
        "competitors": competitors_data,
        "voc": {
            "meta": voc_meta,
            "clusters": voc_clusters,
        },
        "blueprint": blueprint_data,
    }


def _assert_no_pii_in_html(html: str) -> None:
    if _EMAIL_CHECK_RE.search(html):
        raise ValueError("Generated dashboard HTML contains an email address.")
    cleaned_for_handle_check = re.sub(
        r"@(?:media|keyframes|import|font-face|layer|supports|tailwindcss)[^\s;]*", "", html
    )
    cleaned_for_handle_check = re.sub(r"@[0-9]+(?:\.[0-9]+)*", "", cleaned_for_handle_check)
    if _HANDLE_CHECK_RE.search(cleaned_for_handle_check):
        raise ValueError("Generated dashboard HTML contains an @handle.")


def render_dashboard_html(payload: dict[str, Any]) -> str:
    """Render self-contained layman-friendly bilingual (EN/IT) & mobile HTML dashboard."""
    safe_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Post-Maturita 18-21 | Travel Business Opportunity</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.7/dist/chart.umd.min.js"></script>
  <style>
    :root {{
      --bg-canvas: #f8f7f4;
      --ink: #0f172a;
    }}
    body {{
      background-color: var(--bg-canvas);
      color: var(--ink);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Inter, Roboto, sans-serif;
    }}
    .no-scrollbar::-webkit-scrollbar {{ display: none; }}
    .no-scrollbar {{ -ms-overflow-style: none; scrollbar-width: none; }}
    .tab-btn {{
      min-height: 44px;
      flex-shrink: 0;
    }}
    .tab-btn.active {{
      background-color: #0f172a;
      color: #ffffff;
    }}
    .filter-pill {{
      min-height: 38px;
    }}
    .filter-pill.active {{
      background-color: #047857;
      color: #ffffff;
      border-color: #047857;
    }}
    .lang-btn.active {{
      background-color: #ffffff;
      color: #0f172a;
    }}
    .card-surface {{
      background: #ffffff;
      border: 1px solid #e2e8f0;
      border-radius: 0.75rem;
      box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
    }}
    @media print {{
      .no-print {{ display: none !important; }}
    }}
  </style>
</head>
<body class="min-h-screen antialiased">
  <header class="bg-slate-900 text-white border-b border-slate-800">
    <div class="max-w-7xl mx-auto px-4 sm:px-6 py-5 sm:py-6 flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4">
      <div class="flex-1 min-w-0">
        <div class="flex flex-wrap items-center justify-between gap-3 mb-2">
          <div class="inline-flex items-center gap-2 text-xs uppercase tracking-wider text-amber-300 font-semibold">
            <span data-i18n="hdr_eyebrow">Italian Youth Travel Business Research</span>
            <span>&bull;</span>
            <span><span data-i18n="hdr_updated">Updated</span> <span id="hdr-date"></span></span>
          </div>
          <div class="inline-flex items-center rounded-lg bg-slate-800 p-1 border border-slate-700 no-print" role="group" aria-label="Language switcher">
            <button type="button" id="lang-en" class="lang-btn active px-3 py-1.5 rounded-md text-xs font-bold transition min-h-[34px]">EN</button>
            <button type="button" id="lang-it" class="lang-btn px-3 py-1.5 rounded-md text-xs font-bold text-slate-300 hover:text-white transition min-h-[34px]">IT</button>
          </div>
        </div>
        <h1 class="text-xl sm:text-3xl font-bold tracking-tight" data-i18n="hdr_title">Real-World Trips After High School (Ages 18–21)</h1>
        <p class="text-slate-300 text-xs sm:text-sm mt-1" id="hdr-subtitle"></p>
      </div>
      <div class="flex flex-wrap gap-2 text-xs">
        <span class="px-3 py-1.5 rounded-full bg-emerald-900/70 border border-emerald-700 text-emerald-200 font-medium" data-i18n="pill_alcohol">Zero Alcohol</span>
        <span class="px-3 py-1.5 rounded-full bg-emerald-900/70 border border-emerald-700 text-emerald-200 font-medium" data-i18n="pill_phone">Daytime Phone-Free</span>
        <span class="px-3 py-1.5 rounded-full bg-amber-900/70 border border-amber-700 text-amber-200 font-medium" data-i18n="pill_dest">Target Destinations Abroad</span>
      </div>
    </div>
  </header>

  <nav class="bg-white border-b border-slate-200 sticky top-0 z-20 no-print">
    <div class="max-w-7xl mx-auto px-4 sm:px-6 py-2.5 flex overflow-x-auto no-scrollbar sm:flex-wrap gap-2">
      <button class="tab-btn active px-3.5 sm:px-4 py-2 rounded-lg text-xs sm:text-sm font-semibold whitespace-nowrap transition" data-tab="overview" data-i18n="tab_overview">1. The Big Picture</button>
      <button class="tab-btn px-3.5 sm:px-4 py-2 rounded-lg text-xs sm:text-sm font-semibold text-slate-700 hover:bg-slate-100 whitespace-nowrap transition" data-tab="competitors"><span data-i18n="tab_competitors">2. Other Companies</span> (<span id="nav-comp-count">7</span>)</button>
      <button class="tab-btn px-3.5 sm:px-4 py-2 rounded-lg text-xs sm:text-sm font-semibold text-slate-700 hover:bg-slate-100 whitespace-nowrap transition" data-tab="voc" data-i18n="tab_voc">3. What Travelers Complain About</button>
      <button class="tab-btn px-3.5 sm:px-4 py-2 rounded-lg text-xs sm:text-sm font-semibold text-slate-700 hover:bg-slate-100 whitespace-nowrap transition" data-tab="blueprint" data-i18n="tab_blueprint">4. How We Win &amp; Next Steps</button>
    </div>
  </nav>

  <main class="max-w-7xl mx-auto px-4 sm:px-6 py-6 sm:py-8">
    <!-- TAB 1: OVERVIEW -->
    <section id="tab-overview" class="tab-panel space-y-6 sm:space-y-8">
      <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 sm:gap-4">
        <div class="card-surface p-4 sm:p-5">
          <p class="text-xs font-semibold uppercase tracking-wider text-slate-500" data-i18n="kpi1_lbl">Companies Checked</p>
          <p class="text-2xl sm:text-3xl font-bold text-slate-900 mt-1" id="kpi-competitors">7</p>
          <p class="text-xs text-slate-600 mt-1" data-i18n="kpi1_sub">Party trips, social group tours, and nature camps</p>
        </div>
        <div class="card-surface p-4 sm:p-5">
          <p class="text-xs font-semibold uppercase tracking-wider text-slate-500" data-i18n="kpi2_lbl">Who This Is For</p>
          <p class="text-xl sm:text-2xl font-bold text-slate-900 mt-1" data-i18n="kpi2_val">Ages 18–21 Only</p>
          <p class="text-xs text-slate-600 mt-1" data-i18n="kpi2_sub">High school grads—not mixed with 35-year-olds</p>
        </div>
        <div class="card-surface p-4 sm:p-5">
          <p class="text-xs font-semibold uppercase tracking-wider text-slate-500" data-i18n="kpi3_lbl">What Makes Us Different</p>
          <p class="text-lg sm:text-xl font-bold text-emerald-700 mt-1" data-i18n="kpi3_val">No Alcohol + Less Phone</p>
          <p class="text-xs text-slate-600 mt-1" data-i18n="kpi3_sub">Real hands-on work with local people abroad</p>
        </div>
        <div class="card-surface p-4 sm:p-5">
          <p class="text-xs font-semibold uppercase tracking-wider text-slate-500" data-i18n="kpi4_lbl">Who Backs Safety &amp; Contracts</p>
          <p class="text-xl sm:text-2xl font-bold text-amber-700 mt-1" data-i18n="kpi4_val">Italian Partner Agency</p>
          <p class="text-xs text-slate-600 mt-1" data-i18n="kpi4_sub">Licensed Italian agency handling flights &amp; insurance</p>
        </div>
      </div>

      <div class="grid grid-cols-1 lg:grid-cols-12 gap-5 sm:gap-6">
        <div class="card-surface p-4 sm:p-6 lg:col-span-7">
          <div class="flex flex-wrap items-start justify-between gap-3 mb-3">
            <div>
              <h2 class="text-base sm:text-lg font-bold text-slate-900" data-i18n="map_title">Where We Fit vs. Everyone Else</h2>
              <p class="text-xs text-slate-600 mt-0.5" data-i18n="map_sub">
                Nobody else offers a safe, alcohol-free, real-world growth trip abroad just for 18–21s
              </p>
            </div>
            <span class="text-xs px-2.5 py-1 rounded-full bg-emerald-50 text-emerald-800 border border-emerald-200 font-semibold" data-i18n="map_badge">Our Open Space</span>
          </div>
          <div id="positioning-map-container" class="w-full"></div>
          <p id="map-simple-explain" class="mt-3 pt-3 border-t border-slate-100 text-xs text-slate-600 leading-relaxed"></p>
        </div>

        <div class="card-surface p-4 sm:p-6 lg:col-span-5 flex flex-col justify-center">
          <h2 class="text-base sm:text-lg font-bold text-slate-900 mb-3" data-i18n="exec_title">In Plain Words: Why This Works</h2>
          <p id="exec-summary" class="text-sm text-slate-700 leading-relaxed"></p>
        </div>
      </div>

      <div>
        <h2 class="text-base sm:text-lg font-bold text-slate-900 mb-3" data-i18n="angles_title">3 Best Reasons Customers Will Choose Us</h2>
        <div id="angles-grid" class="grid grid-cols-1 md:grid-cols-3 gap-4"></div>
      </div>
    </section>

    <!-- TAB 2: COMPETITORS -->
    <section id="tab-competitors" class="tab-panel hidden space-y-5 sm:space-y-6">
      <div class="card-surface p-4 flex flex-col md:flex-row md:items-center md:justify-between gap-4">
        <div class="flex flex-wrap gap-2" id="tier-filters">
          <button class="filter-pill active px-3.5 py-1.5 rounded-full text-xs font-semibold border border-slate-300 transition" data-tier="all" data-i18n="flt_all">All Companies</button>
          <button class="filter-pill px-3.5 py-1.5 rounded-full text-xs font-semibold border border-slate-300 text-slate-700 hover:bg-slate-50 transition" data-tier="direct_youth_maturita" data-i18n="flt_youth">Youth &amp; Post-High School</button>
          <button class="filter-pill px-3.5 py-1.5 rounded-full text-xs font-semibold border border-slate-300 text-slate-700 hover:bg-slate-50 transition" data-tier="social_adventure_group" data-i18n="flt_social">Social Group Tours</button>
          <button class="filter-pill px-3.5 py-1.5 rounded-full text-xs font-semibold border border-slate-300 text-slate-700 hover:bg-slate-50 transition" data-tier="formative_nature_volunteer" data-i18n="flt_nature">Nature &amp; Learning Trips</button>
        </div>
        <div class="w-full md:w-72">
          <input id="comp-search" type="search" placeholder="Search company, age, price..." class="w-full px-3.5 py-2 text-base sm:text-sm border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-slate-900 min-h-[42px]" />
        </div>
      </div>

      <div id="competitor-cards" class="grid grid-cols-1 lg:grid-cols-2 gap-4 sm:gap-5"></div>
    </section>

    <!-- TAB 3: VOC PAIN POINTS -->
    <section id="tab-voc" class="tab-panel hidden space-y-6">
      <div class="card-surface p-4 sm:p-6">
        <div class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2 mb-3">
          <div>
            <h2 class="text-base sm:text-lg font-bold text-slate-900" data-i18n="voc_title">Top Customer Complaints (Ranked by Urgency)</h2>
            <p class="text-xs text-slate-600 mt-0.5" data-i18n="voc_sub">
              Urgency Score = (how many people complained) × (how serious it was, 1–5) × (1.5 if recent). There is no upper limit—more complaints push the score higher.
            </p>
          </div>
          <span id="voc-badge" class="self-start sm:self-auto text-xs px-3 py-1 rounded-full bg-slate-100 text-slate-700 font-semibold"></span>
        </div>
        <div id="voc-takeaway" class="hidden mb-5 rounded-lg bg-emerald-50 border border-emerald-200 p-3.5 text-xs sm:text-sm text-emerald-950"></div>
        <div id="voc-chart-wrap" class="hidden">
          <div class="h-72 sm:h-80">
            <canvas id="vocChart"></canvas>
          </div>
          <div id="voc-mobile-cards" class="md:hidden mt-6 space-y-3"></div>
          <div id="voc-table-wrap" class="hidden md:block mt-6 overflow-x-auto"></div>
        </div>
        <div id="voc-empty-state" class="hidden rounded-xl border border-amber-200 bg-amber-50/70 p-5 sm:p-6">
          <h3 class="text-base font-bold text-amber-900" data-i18n="voc_empty_title">No Customer Reviews Loaded Yet</h3>
          <p class="text-sm text-amber-900/90 mt-2 leading-relaxed" data-i18n="voc_empty_body">
            Add public search results or reviews to see what customers complain about most.
          </p>
        </div>
      </div>
    </section>

    <!-- TAB 4: HOW WE WIN & NEXT STEPS -->
    <section id="tab-blueprint" class="tab-panel hidden space-y-6">
      <div id="blueprint-content" class="space-y-6"></div>
    </section>
  </main>

  <script id="dashboard-data" type="application/json">{safe_json}</script>
  <script>
    const DATA = JSON.parse(document.getElementById("dashboard-data").textContent);

    const I18N = {{
      en: {{
        hdr_eyebrow: "Italian Youth Travel Business Research",
        hdr_updated: "Updated",
        hdr_title: "Real-World Trips After High School (Ages 18–21)",
        hdr_subtitle: "Built for curious 18–21 students and the parents who fund their trips",
        pill_alcohol: "Zero Alcohol",
        pill_phone: "Daytime Phone-Free",
        pill_dest: "Target Destinations Abroad",
        tab_overview: "1. The Big Picture",
        tab_competitors: "2. Other Companies",
        tab_voc: "3. What Travelers Complain About",
        tab_blueprint: "4. How We Win & Next Steps",
        kpi1_lbl: "Companies Checked",
        kpi1_sub: "Party trips, social group tours, and nature camps",
        kpi2_lbl: "Who This Is For",
        kpi2_val: "Ages 18–21 Only",
        kpi2_sub: "High school grads—not mixed with 35-year-olds",
        kpi3_lbl: "What Makes Us Different",
        kpi3_val: "No Alcohol + Less Phone",
        kpi3_sub: "Real hands-on work with local people abroad",
        kpi4_lbl: "Who Backs Safety & Contracts",
        kpi4_val: "Licensed Agency",
        kpi4_sub: "Italian tour operator handling flights & insurance",
        map_title: "Where We Fit vs. Everyone Else",
        map_sub: "Nobody else offers a safe, alcohol-free, real-world growth trip abroad just for 18–21s",
        map_badge: "Our Open Space",
        map_quadrant: "OPEN OPPORTUNITY",
        map_x_left: "← Mostly Partying & Nightlife",
        map_x_right: "Real-World Learning & Growth →",
        map_y_top: "↑ Safe & Built Just for 18–21s",
        map_y_bottom: "↓ Mixed Ages (18–40) / Loose",
        map_our_venture: "Our Idea",
        map_simple_explain: "How to read this chart: Companies further to the right offer more real-world learning; companies higher up are safer and built specifically for 18–21s. Our green dot sits alone in the top-right because no competitor combines both.",
        exec_title: "In Plain Words: Why This Works",
        exec_plain_summary: "Most Italian youth trips fall into two traps: beach-club party holidays for teens (which parents worry about), or big social tours for ages 18–40 with hidden extra cash costs and no real rules. Meanwhile, 18–21s and their parents actually want one clear upfront price, a safe small group of the same age, real local immersion abroad, and zero surprise bills—all backed by a licensed Italian travel agency.",
        angles_title: "3 Best Reasons Customers Will Choose Us",
        angle_prefix: "Winning Point",
        plain_angles: [
          "One Clear Price (No Surprise Extra Cash): Unlike competitors that advertise a low price and then charge extra cash pots on the trip, parents pay one transparent price covering flights, stays, meals, and travel insurance.",
          "Safe & Backed by a Real Italian Agency: Parents get real contracts, 24/7 emergency support, vetted local guides, and a daily evening check-in—not an untrained social-media influencer running the trip.",
          "Real Growth Without Alcohol or Constant Phones: Designed strictly for 18–21 high-school graduates who want real-world adventure abroad instead of crowded clubbing islands."
        ],
        flt_all: "All Companies",
        flt_youth: "Youth & Post-High School",
        flt_social: "Social Group Tours",
        flt_nature: "Nature & Learning Trips",
        search_ph: "Search company, age, price...",
        no_comp_match: "No companies match your search.",
        lbl_age: "Who Joins (Age)",
        lbl_price: "Typical Price",
        lbl_style: "What the Trip Feels Like",
        lbl_costs: "Extra Costs Not Included",
        lbl_alcohol: "Alcohol & Party Culture",
        lbl_phone: "Phone Rules",
        lbl_trust: "What Reassures Parents",
        lbl_gap: "What They Are Missing (Our Advantage)",
        voc_title: "Top Customer Complaints (Ranked by Urgency)",
        voc_sub: "Urgency Score = (people complaining) × (seriousness 1–5) × (1.5 if recent). There is no upper cap—more complaints push the score higher.",
        voc_takeaway_prefix: "Main Takeaway:",
        voc_takeaway_body: "Surprise extra fees and shared cash pots are the #1 reason travelers regret existing group tours (score 15.0 across 3 recent complaints), followed by cramped last-minute hotels and disorganized trips.",
        voc_clusters_unit: "Complaint Topics",
        voc_insights_unit: "Reviews Checked",
        voc_empty_title: "No Customer Reviews Loaded Yet",
        voc_empty_body: "Add public search results or reviews to see what customers complain about most.",
        voc_th_cat: "Topic",
        voc_th_comp: "What Went Wrong",
        voc_th_ment: "People Mentioned",
        voc_th_sev: "How Serious (1–5)",
        voc_th_score: "Urgency Score",
        voc_th_ops: "Companies Mentioned"
      }},
      it: {{
        hdr_eyebrow: "Ricerca di Mercato Viaggi Giovani Italia",
        hdr_updated: "Aggiornato",
        hdr_title: "Viaggi Veri Dopo la Maturità (18–21 Anni)",
        hdr_subtitle: "Pensato per neodiplomati curiosi (18–21) e per i genitori che finanziano il viaggio",
        pill_alcohol: "Zero Alcol",
        pill_phone: "Senza Telefono di Giorno",
        pill_dest: "Destinazioni Selezionate All'Estero",
        tab_overview: "1. Quadro Semplice",
        tab_competitors: "2. Altri Operatori",
        tab_voc: "3. Cosa Lamentano i Clienti",
        tab_blueprint: "4. Come Vincere e Prossimi Passi",
        kpi1_lbl: "Aziende Analizzate",
        kpi1_sub: "Viaggi festa, tour di gruppo social e campi natura",
        kpi2_lbl: "A Chi È Rivolto",
        kpi2_val: "Solo 18–21 Anni",
        kpi2_sub: "Solo neodiplomati, mai mescolati con 35enni",
        kpi3_lbl: "Cosa Ci Rende Unici",
        kpi3_val: "Zero Alcol + Poco Telefono",
        kpi3_sub: "Esperienze pratiche a contatto diretto con i locali",
        kpi4_lbl: "Chi Garantisce Sicurezza e Contratti",
        kpi4_val: "Agenzia Autorizzata",
        kpi4_sub: "Tour operator italiano per voli, hotel e polizze",
        map_title: "Dove Ci Posizioniamo Rispetto agli Altri",
        map_sub: "Nessun altro offre un viaggio formativo estero sicuro e senza alcol solo per 18–21enni",
        map_badge: "Spazio Libero",
        map_quadrant: "OPPORTUNITÀ LIBERA",
        map_x_left: "← Soprattutto Feste e Discoteche",
        map_x_right: "Crescita ed Esperienze Reali →",
        map_y_top: "↑ Sicuro e Pensato Solo per 18–21",
        map_y_bottom: "↓ Età Miste (18–40) / Poco Strutturato",
        map_our_venture: "La Nostra Idea",
        map_simple_explain: "Come leggere il grafico: più un'azienda è a destra, più offre crescita reale; più è in alto, più è sicura e pensata solo per i 18–21enni. Il nostro punto verde è solo in alto a destra perché nessuno offre entrambe le cose.",
        exec_title: "In Parole Semplici: Perché Funziona",
        exec_plain_summary: "Oggi i viaggi per giovani in Italia hanno due limiti: o sono vacanze di sole feste e discoteche (che spaventano i genitori), oppure sono tour misti 18–40 anni pieni di costi extra sul posto e senza regole chiare. I ragazzi svegli e i loro genitori cercano invece un prezzo tutto-chiaro, un gruppo piccolo della stessa età, esperienze autentiche all'estero e la sicurezza di un tour operator italiano autorizzato.",
        angles_title: "I 3 Motivi Principali per Cui Ci Sceglieranno",
        angle_prefix: "Punto Forte",
        plain_angles: [
          "Un Solo Prezzo Chiaro (Niente Cassa Comune a Sorpresa): I concorrenti mostrano un prezzo basso e poi chiedono altri soldi sul posto. Noi diamo un prezzo trasparente con volo, pasti, guide e assicurazione completa.",
          "Sicurezza Vera con un'Agenzia Italiana Seria: I genitori hanno contratti regolari, assistenza 24/7, referenti locali verificati e un aggiornamento serale — non un influencer improvvisato.",
          "Crescita Reale Senza Alcol e Senza Social Continui: Pensato solo per ragazzi di 18–21 anni che vogliono mettersi alla prova all'estero invece di chiudersi nelle solite discoteche estive."
        ],
        flt_all: "Tutte le Aziende",
        flt_youth: "Viaggi Giovani e Maturità",
        flt_social: "Viaggi di Gruppo Social",
        flt_nature: "Natura e Formazione",
        search_ph: "Cerca azienda, età, prezzo...",
        no_comp_match: "Nessuna azienda trovata con questa ricerca.",
        lbl_age: "Età dei Partecipanti",
        lbl_price: "Prezzo Tipico",
        lbl_style: "Che Tipo di Viaggio È",
        lbl_costs: "Spese Extra Escluse",
        lbl_alcohol: "Alcol e Vita Notturna",
        lbl_phone: "Regole sul Telefono",
        lbl_trust: "Cosa Rassicura i Genitori",
        lbl_gap: "Cosa Manca Loro (Il Nostro Vantaggio)",
        voc_title: "Cosa Lamentano i Clienti (In Ordine di Urgenza)",
        voc_sub: "Punteggio = (persone che si lamentano) × (gravità 1–5) × (1.5 se recente). Non c'è un limite massimo: più lamentele ci sono, più il punteggio sale.",
        voc_takeaway_prefix: "Sintesi Chiara:",
        voc_takeaway_body: "I costi nascosti e la cassa comune variabile sono di gran lunga il motivo principale di delusione (punteggio 15.0 su 3 segnalazioni recenti), seguiti da hotel scadenti svelati tardi e organizzazione improvvisata.",
        voc_clusters_unit: "Temi di Lamentela",
        voc_insights_unit: "Recensioni Analizzate",
        voc_empty_title: "Nessuna Recensione Caricata",
        voc_empty_body: "Aggiungi recensioni pubbliche per visualizzare cosa lamentano di più i clienti.",
        voc_th_cat: "Problema",
        voc_th_comp: "Cosa È Andato Storto",
        voc_th_ment: "Segnalazioni",
        voc_th_sev: "Gravità (1–5)",
        voc_th_score: "Punteggio Urgenza",
        voc_th_ops: "Aziende Coinvolte"
      }}
    }};

    let currentLang = localStorage.getItem("dashboard_lang") === "it" ? "it" : "en";
    let activeTier = "all";
    let searchTerm = "";
    let vocChartInstance = null;

    function t(key) {{
      return (I18N[currentLang] && I18N[currentLang][key]) || I18N.en[key] || key;
    }}

    function esc(str) {{
      return String(str ?? "").replace(/[&<>"']/g, m => ({{
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
      }})[m]);
    }}

    function copyText(text, btn) {{
      const done = () => {{
        btn.textContent = t("copied_btn");
        btn.classList.add("bg-emerald-700", "text-white");
        setTimeout(() => {{
          btn.textContent = t("copy_btn");
          btn.classList.remove("bg-emerald-700", "text-white");
        }}, 1400);
      }};
      if (navigator.clipboard && navigator.clipboard.writeText) {{
        navigator.clipboard.writeText(text).then(done).catch(() => fallbackCopy(text, done));
      }} else {{
        fallbackCopy(text, done);
      }}
    }}

    function fallbackCopy(text, cb) {{
      const ta = document.createElement("textarea");
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      try {{ document.execCommand("copy"); }} catch (e) {{}}
      document.body.removeChild(ta);
      cb();
    }}

    function renderStaticTranslations() {{
      document.documentElement.lang = currentLang;
      document.querySelectorAll("[data-i18n]").forEach(el => {{
        el.textContent = t(el.dataset.i18n);
      }});
      document.getElementById("hdr-subtitle").innerHTML = t("hdr_subtitle");
      document.getElementById("comp-search").placeholder = t("search_ph");
      document.getElementById("lang-en").classList.toggle("active", currentLang === "en");
      document.getElementById("lang-en").classList.toggle("text-slate-300", currentLang !== "en");
      document.getElementById("lang-it").classList.toggle("active", currentLang === "it");
      document.getElementById("lang-it").classList.toggle("text-slate-300", currentLang !== "it");
    }}

    function renderOverview() {{
      document.getElementById("hdr-date").textContent = DATA.generated_date;
      document.getElementById("nav-comp-count").textContent = DATA.competitor_count;
      document.getElementById("kpi-competitors").textContent = DATA.competitor_count;
      document.getElementById("exec-summary").textContent = t("exec_plain_summary");
      document.getElementById("map-simple-explain").textContent = t("map_simple_explain");

      const anglesGrid = document.getElementById("angles-grid");
      anglesGrid.innerHTML = "";
      (t("plain_angles") || []).forEach((angle, idx) => {{
        const card = document.createElement("div");
        card.className = "card-surface p-4 sm:p-5 border-t-4 border-t-emerald-700";
        card.innerHTML = `
          <span class="text-xs font-bold uppercase tracking-wider text-emerald-700">${{esc(t("angle_prefix"))}} #${{idx + 1}}</span>
          <p class="text-sm font-medium text-slate-800 mt-2 leading-relaxed">${{esc(angle)}}</p>
        `;
        anglesGrid.appendChild(card);
      }});

      const W = 680, H = 400, PAD_X = 48, PAD_TOP = 46, PAD_BOT = 68;
      const toX = v => PAD_X + (v / 100) * (W - PAD_X * 2);
      const toY = v => (H - PAD_BOT) - (v / 100) * (H - PAD_TOP - PAD_BOT);
      const midX = W / 2;
      const midY = PAD_TOP + (H - PAD_TOP - PAD_BOT) / 2;

      const dots = DATA.competitors.map(c => {{
        const l = c.layout || {{x: 50, y: 50, dx: 0, dy: -12, anchor: "middle"}};
        const cx = toX(l.x), cy = toY(l.y);
        const shortName = c.name.split(" (")[0].replace("WWF Travel - Vacanze Giovani 18-21", "WWF Young 18-21");
        return `
          <g>
            <circle cx="${{cx}}" cy="${{cy}}" r="7" fill="#334155" stroke="#ffffff" stroke-width="2"></circle>
            <text x="${{cx + l.dx}}" y="${{cy + l.dy}}" text-anchor="${{l.anchor}}" font-size="11.5" font-weight="600" fill="#1e293b">${{esc(shortName)}}</text>
          </g>
        `;
      }}).join("");

      const tx = toX(88), ty = toY(90);
      document.getElementById("positioning-map-container").innerHTML = `
        <svg viewBox="0 0 ${{W}} ${{H}}" class="w-full h-auto" role="img" aria-label="Where We Fit vs. Everyone Else">
          <rect x="${{midX}}" y="${{PAD_TOP}}" width="${{W - PAD_X - midX}}" height="${{midY - PAD_TOP}}" fill="#ecfdf5" stroke="#a7f3d0" stroke-dasharray="4 4" rx="6"></rect>
          <text x="${{W - PAD_X - 8}}" y="${{PAD_TOP + 18}}" text-anchor="end" font-size="10.5" font-weight="700" fill="#065f46">${{esc(t("map_quadrant"))}}</text>
          <line x1="${{PAD_X}}" y1="${{midY}}" x2="${{W - PAD_X}}" y2="${{midY}}" stroke="#cbd5e1" stroke-width="1.5"></line>
          <line x1="${{midX}}" y1="${{PAD_TOP}}" x2="${{midX}}" y2="${{H - PAD_BOT}}" stroke="#cbd5e1" stroke-width="1.5"></line>
          <rect x="${{PAD_X}}" y="${{PAD_TOP}}" width="${{W - PAD_X*2}}" height="${{H - PAD_TOP - PAD_BOT}}" fill="none" stroke="#cbd5e1" stroke-width="1"></rect>
          <text x="${{midX}}" y="${{PAD_TOP - 14}}" text-anchor="middle" font-size="11.5" font-weight="600" fill="#334155">${{esc(t("map_y_top"))}}</text>
          <text x="${{midX}}" y="${{H - PAD_BOT + 18}}" text-anchor="middle" font-size="11" fill="#64748b">${{esc(t("map_y_bottom"))}}</text>
          <text x="${{PAD_X}}" y="${{H - 14}}" font-size="11" fill="#64748b">${{esc(t("map_x_left"))}}</text>
          <text x="${{W - PAD_X}}" y="${{H - 14}}" text-anchor="end" font-size="11" fill="#64748b">${{esc(t("map_x_right"))}}</text>
          ${{dots}}
          <g>
            <circle cx="${{tx}}" cy="${{ty}}" r="10" fill="#047857" stroke="#ffffff" stroke-width="2.5"></circle>
            <text x="${{tx}}" y="${{ty + 22}}" text-anchor="end" font-size="12" font-weight="700" fill="#065f46">${{esc(t("map_our_venture"))}}</text>
          </g>
        </svg>
      `;
    }}

    function renderCompetitors() {{
      const container = document.getElementById("competitor-cards");
      const filtered = DATA.competitors.filter(c => {{
        const tierOk = activeTier === "all" || c.tier_key === activeTier;
        const priceTxt = currentLang === "it" ? c.price_display_it : c.price_display_en;
        const blob = [c.name, c.target_age, c.trip_style, priceTxt, ...c.gaps, ...c.parent_trust].join(" ").toLowerCase();
        const searchOk = !searchTerm || blob.includes(searchTerm);
        return tierOk && searchOk;
      }});
      if (!filtered.length) {{
        container.innerHTML = `<div class="card-surface p-6 text-sm text-slate-600 lg:col-span-2">${{esc(t("no_comp_match"))}}</div>`;
        return;
      }}
      container.innerHTML = filtered.map(c => {{
        const tierLbl = currentLang === "it" ? c.tier_label_it : c.tier_label_en;
        const srcLbl = currentLang === "it" ? c.source_label_it : c.source_label_en;
        const priceLbl = currentLang === "it" ? c.price_display_it : c.price_display_en;
        return `
          <article class="card-surface p-4 sm:p-6 flex flex-col justify-between space-y-4">
            <div>
              <div class="flex flex-wrap items-start justify-between gap-2">
                <div class="min-w-0">
                  <h3 class="text-base sm:text-lg font-bold text-slate-900">${{esc(c.name)}}</h3>
                  <p class="text-xs text-slate-500 mt-0.5 truncate">${{esc(c.base_url)}}</p>
                </div>
                <div class="flex flex-wrap gap-1.5">
                  <span class="px-2.5 py-1 rounded-full text-xs font-semibold bg-slate-100 text-slate-800">${{esc(tierLbl)}}</span>
                  <span class="px-2.5 py-1 rounded-full text-xs font-medium bg-amber-50 text-amber-900 border border-amber-200">${{esc(srcLbl)}}</span>
                </div>
              </div>
              <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5 sm:gap-3 mt-4 text-xs bg-slate-50 rounded-lg p-3 border border-slate-100">
                <div><span class="font-semibold text-slate-500 block">${{esc(t("lbl_age"))}}</span><span class="text-slate-900 font-medium">${{esc(c.target_age)}}</span></div>
                <div><span class="font-semibold text-slate-500 block">${{esc(t("lbl_price"))}}</span><span class="text-slate-900 font-medium">${{esc(priceLbl)}}</span></div>
              </div>
              <dl class="mt-4 space-y-2.5 text-xs text-slate-700 leading-relaxed">
                <div><dt class="font-bold text-slate-900 inline">${{esc(t("lbl_style"))}}: </dt><dd class="inline">${{esc(c.trip_style)}}</dd></div>
                <div><dt class="font-bold text-slate-900 inline">${{esc(t("lbl_costs"))}}: </dt><dd class="inline">${{esc((c.hidden_costs || []).join("; ") || "—")}}</dd></div>
                <div><dt class="font-bold text-slate-900 inline">${{esc(t("lbl_alcohol"))}}: </dt><dd class="inline">${{esc(c.alcohol_stance)}}</dd></div>
                <div><dt class="font-bold text-slate-900 inline">${{esc(t("lbl_phone"))}}: </dt><dd class="inline">${{esc(c.phone_rules)}}</dd></div>
                <div><dt class="font-bold text-slate-900 inline">${{esc(t("lbl_trust"))}}: </dt><dd class="inline">${{esc((c.parent_trust || []).join("; ") || "—")}}</dd></div>
              </dl>
            </div>
            <div class="pt-3 border-t border-slate-100">
              <p class="text-xs font-bold uppercase tracking-wider text-rose-700 mb-1">${{esc(t("lbl_gap"))}}</p>
              <ul class="list-disc pl-4 text-xs text-slate-700 space-y-1">
                ${{(c.gaps || []).map(g => `<li>${{esc(g)}}</li>`).join("")}}
              </ul>
            </div>
          </article>
        `;
      }}).join("");
    }}

    function renderVoC() {{
      const clusters = DATA.voc.clusters || [];
      document.getElementById("voc-badge").textContent =
        `${{clusters.length}} ${{t("voc_clusters_unit")}} (${{DATA.voc.meta.insight_count}} ${{t("voc_insights_unit")}})`;

      const takeaway = document.getElementById("voc-takeaway");
      if (!clusters.length) {{
        takeaway.classList.add("hidden");
        document.getElementById("voc-empty-state").classList.remove("hidden");
        document.getElementById("voc-chart-wrap").classList.add("hidden");
        return;
      }}
      takeaway.classList.remove("hidden");
      takeaway.innerHTML = `<strong>${{esc(t("voc_takeaway_prefix"))}}</strong> ${{esc(t("voc_takeaway_body"))}}`;
      document.getElementById("voc-empty-state").classList.add("hidden");
      document.getElementById("voc-chart-wrap").classList.remove("hidden");

      const isMobile = window.innerWidth < 640;
      const chartLabels = clusters.map(c =>
        isMobile && c.complaint.length > 26 ? c.complaint.slice(0, 24) + "..." : c.complaint
      );

      if (window.Chart) {{
        if (vocChartInstance) {{
          vocChartInstance.destroy();
        }}
        vocChartInstance = new Chart(document.getElementById("vocChart"), {{
          type: "bar",
          data: {{
            labels: chartLabels,
            datasets: [{{
              label: t("voc_th_score"),
              data: clusters.map(c => c.gap_score),
              backgroundColor: "#047857",
              borderRadius: 6
            }}]
          }},
          options: {{
            indexAxis: "y",
            responsive: true,
            maintainAspectRatio: false,
            plugins: {{ legend: {{ display: false }} }}
          }}
        }});
      }}

      document.getElementById("voc-mobile-cards").innerHTML = clusters.map(c => {{
        const catLbl = currentLang === "it" ? c.category_label_it : c.category_label_en;
        return `
          <div class="rounded-lg border border-slate-200 p-3.5 bg-slate-50/70 space-y-1.5 text-xs">
            <div class="flex items-center justify-between gap-2">
              <span class="font-bold text-slate-900">${{esc(catLbl)}}</span>
              <span class="px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800 font-bold">${{esc(t("voc_th_score"))}}: ${{c.gap_score.toFixed(1)}}</span>
            </div>
            <p class="text-slate-800 font-medium">${{esc(c.complaint)}}</p>
            <p class="text-slate-600">${{esc(t("voc_th_ops"))}}: ${{esc(c.competitors.join(", "))}} &bull; ${{esc(t("voc_th_ment"))}}: ${{c.mention_count}} &bull; ${{esc(t("voc_th_sev"))}}: ${{c.avg_severity.toFixed(1)}}/5</p>
          </div>
        `;
      }}).join("");

      document.getElementById("voc-table-wrap").innerHTML = `
        <table class="w-full text-left border-collapse text-xs">
          <thead>
            <tr class="border-b border-slate-200 text-slate-500 uppercase">
              <th class="py-2 pr-3">${{esc(t("voc_th_cat"))}}</th>
              <th class="py-2 pr-3">${{esc(t("voc_th_comp"))}}</th>
              <th class="py-2 pr-3">${{esc(t("voc_th_ment"))}}</th>
              <th class="py-2 pr-3">${{esc(t("voc_th_sev"))}}</th>
              <th class="py-2 pr-3">${{esc(t("voc_th_score"))}}</th>
              <th class="py-2">${{esc(t("voc_th_ops"))}}</th>
            </tr>
          </thead>
          <tbody>
            ${{clusters.map(c => {{
              const catLbl = currentLang === "it" ? c.category_label_it : c.category_label_en;
              return `
                <tr class="border-b border-slate-100">
                  <td class="py-2.5 pr-3 font-semibold">${{esc(catLbl)}}</td>
                  <td class="py-2.5 pr-3">${{esc(c.complaint)}}</td>
                  <td class="py-2.5 pr-3">${{c.mention_count}}</td>
                  <td class="py-2.5 pr-3">${{c.avg_severity.toFixed(1)}} / 5</td>
                  <td class="py-2.5 pr-3 font-bold text-emerald-700">${{c.gap_score.toFixed(1)}}</td>
                  <td class="py-2.5">${{esc(c.competitors.join(", "))}}</td>
                </tr>
              `;
            }}).join("")}}
          </tbody>
        </table>
      `;
    }}

    function renderBlueprint() {{
      const bp = DATA.blueprint;
      const root = document.getElementById("blueprint-content");
      if (!bp || !bp.present) {{
        root.innerHTML = `<div class="card-surface p-6 text-sm text-slate-600">No action plan found.</div>`;
        return;
      }}
      const content = currentLang === "it" ? bp.it : bp.en;
      root.innerHTML = `
        <div class="card-surface p-4 sm:p-6">
          <h2 class="text-base sm:text-lg font-bold text-slate-900 mb-3">${{esc(content.evidence_title)}}</h2>
          <ul class="list-disc pl-5 text-sm text-slate-700 space-y-2">
            ${{(content.evidence || []).map(b => `<li>${{esc(b)}}</li>`).join("")}}
          </ul>
        </div>
        <div class="grid grid-cols-1 lg:grid-cols-2 gap-4 sm:gap-5">
          ${{(content.recs || []).map(rec => `
            <article class="card-surface p-4 sm:p-6 border-t-4 border-t-amber-600 space-y-3">
              <h3 class="text-base font-bold text-slate-900">${{esc(rec.title)}}</h3>
              <ul class="list-disc pl-5 text-xs sm:text-sm text-slate-700 space-y-1.5 leading-relaxed">
                ${{(rec.points || []).map(pt => `<li>${{esc(pt)}}</li>`).join("")}}
              </ul>
            </article>
          `).join("")}}
        </div>
        <div class="card-surface p-4 sm:p-6 bg-emerald-50/50 border-emerald-200">
          <h2 class="text-base sm:text-lg font-bold text-emerald-950 mb-3">${{esc(content.pilot_title)}}</h2>
          <ol class="list-decimal pl-5 text-sm text-slate-800 space-y-2">
            ${{(content.pilot || []).map(st => `<li>${{esc(st)}}</li>`).join("")}}
          </ol>
        </div>
      `;
    }}

    function renderAll() {{
      renderStaticTranslations();
      renderOverview();
      renderCompetitors();
      renderVoC();
      renderBlueprint();
    }}

    document.getElementById("lang-en").addEventListener("click", () => {{
      currentLang = "en";
      localStorage.setItem("dashboard_lang", "en");
      renderAll();
    }});
    document.getElementById("lang-it").addEventListener("click", () => {{
      currentLang = "it";
      localStorage.setItem("dashboard_lang", "it");
      renderAll();
    }});

    document.querySelectorAll(".filter-pill").forEach(btn => {{
      btn.addEventListener("click", () => {{
        document.querySelectorAll(".filter-pill").forEach(b => b.classList.remove("active"));
        btn.classList.add("active");
        activeTier = btn.dataset.tier;
        renderCompetitors();
      }});
    }});
    document.getElementById("comp-search").addEventListener("input", e => {{
      searchTerm = e.target.value.trim().toLowerCase();
      renderCompetitors();
    }});

    document.querySelectorAll(".tab-btn").forEach(btn => {{
      btn.addEventListener("click", () => {{
        document.querySelectorAll(".tab-btn").forEach(b => {{
          b.classList.remove("active");
          b.classList.add("text-slate-700");
        }});
        btn.classList.add("active");
        btn.classList.remove("text-slate-700");
        const target = btn.dataset.tab;
        document.querySelectorAll(".tab-panel").forEach(p => p.classList.add("hidden"));
        document.getElementById("tab-" + target).classList.remove("hidden");
      }});
    }});

    renderAll();
  </script>
</body>
</html>
"""
    _assert_no_pii_in_html(html)
    return html


def build_dashboard(
    profiles_json: Path = DEFAULT_PROFILES_JSON,
    manual_yaml: Path = DEFAULT_MANUAL_YAML,
    voc_json: Path = DEFAULT_VOC_JSON,
    matrix_md: Path = DEFAULT_MATRIX_MD,
    kit_md: Path = DEFAULT_KIT_MD,
    strategy_md: Path = DEFAULT_STRATEGY_MD,
    output_html: Path = DEFAULT_DASHBOARD_HTML,
    mirror_root_index: bool = True,
) -> Path:
    """Build and write dashboard/index.html (and root index.html for GitHub Pages)."""
    payload = build_dashboard_payload(
        profiles_json=profiles_json,
        manual_yaml=manual_yaml,
        voc_json=voc_json,
        matrix_md=matrix_md,
        kit_md=kit_md,
        strategy_md=strategy_md,
    )
    html = render_dashboard_html(payload)
    output_html.parent.mkdir(parents=True, exist_ok=True)
    output_html.write_text(html, encoding="utf-8")
    if mirror_root_index and output_html == DEFAULT_DASHBOARD_HTML:
        Path("index.html").write_text(html, encoding="utf-8")
    return output_html


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build self-contained executive HTML dashboard (dashboard/index.html)."
    )
    parser.add_argument("--profiles-json", type=Path, default=DEFAULT_PROFILES_JSON)
    parser.add_argument("--manual-yaml", type=Path, default=DEFAULT_MANUAL_YAML)
    parser.add_argument("--voc-json", type=Path, default=DEFAULT_VOC_JSON)
    parser.add_argument("--matrix-md", type=Path, default=DEFAULT_MATRIX_MD)
    parser.add_argument("--kit-md", type=Path, default=DEFAULT_KIT_MD)
    parser.add_argument("--strategy-md", type=Path, default=DEFAULT_STRATEGY_MD)
    parser.add_argument("--output-html", type=Path, default=DEFAULT_DASHBOARD_HTML)
    args = parser.parse_args()

    out = build_dashboard(
        profiles_json=args.profiles_json,
        manual_yaml=args.manual_yaml,
        voc_json=args.voc_json,
        matrix_md=args.matrix_md,
        kit_md=args.kit_md,
        strategy_md=args.strategy_md,
        output_html=args.output_html,
    )
    print(f"Built self-contained dashboard at {out.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
