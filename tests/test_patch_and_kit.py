"""Offline unit tests for patch_fact_sheet_facts.py and generate_validation_kit.py."""

import json
import shutil
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from scripts.generate_validation_kit import (
    LaunchValidationKitPayload,
    generate_validation_kit,
)
from scripts.patch_fact_sheet_facts import patch_profiles


def test_patch_profiles_updates_vibemakers_utravel_and_avventure(tmp_path: Path) -> None:
    prof_copy = tmp_path / "profiles.json"
    manual_copy = tmp_path / "manual.yaml"
    fact_md = tmp_path / "fact_sheet.md"

    shutil.copy(Path("data/competitor_profiles.json"), prof_copy)
    shutil.copy(Path("data/manual_notes.yaml"), manual_copy)

    merged = patch_profiles(
        profiles_json=prof_copy,
        manual_yaml=manual_copy,
        fact_sheet_md=fact_md,
    )
    by_id = {p.competitor_id: p for p in merged}

    assert "NOT stated" in by_id["vibemakers"].alcohol_party_positioning
    assert "NOT stated" in by_id["vibemakers"].digital_detox_or_phone_rules
    assert by_id["utravel"].price_range_eur.min_eur == 460
    assert by_id["utravel"].price_range_eur.max_eur == 3560
    assert by_id["avventure_nel_mondo"].price_range_eur.min_eur == 1200
    assert by_id["avventure_nel_mondo"].price_range_eur.max_eur == 2800

    reloaded = json.loads(prof_copy.read_text(encoding="utf-8"))
    assert len(reloaded) == 4
    assert fact_md.exists()


def test_generate_validation_kit_writes_markdown(tmp_path: Path) -> None:
    out_md = tmp_path / "launch_validation_kit.md"
    mock_client = MagicMock()
    payload = LaunchValidationKitPayload(
        student_landing_headline="Marocco: 10 giorni veri dopo la maturita.",
        student_landing_subheadline="Zero alcol, telefono al minimo, lavoro sul campo e sfide reali fuori dai soliti villaggi.",
        student_value_props_italian=[
            "Zero feste in discoteca: energia su sfide pratiche e incontro reale con comunita locali.",
            "Telefono spento durante le attivita sul campo per vivere davvero il gruppo.",
            "Gruppo chiuso 18-21 anni: solo neodiplomati nella tua stessa fase di vita.",
        ],
        student_social_hooks_ig_tiktok=[
            "Pag ti fa tornare uguale a prima. Dieci giorni nel deserto con zero alcol no.",
            "Dopo la maturita puoi scegliere tra un altro ombrellone o qualcosa che ti mette alla prova.",
            "Niente reel da fare ogni ora: solo tu, il gruppo e una sfida vera in Marocco.",
        ],
        parent_dossier_title="Garanzie Contrattuali, Sicurezza e Prezzo Trasparente (Picus Travel)",
        parent_trust_pillars_italian=[
            "Direzione tecnica e polizze medico-bagaglio tramite l'agenzia partner italiana Picus Travel.",
            "Referenti locali verificati sul posto in Marocco e Kenya con reperibilita 24/7.",
            "Regole chiare su zero alcol e gestione del gruppo 18-21 anni.",
            "Quota trasparente senza sorprese ne cassa comune nascosta.",
        ],
        maturandi_interview_questions=[
            "Cosa ti frena dallo scegliere un classico viaggio maturita tipo Pag o Corfu?",
            "Come reagiresti a 10 giorni senza alcol e con telefono limitato?",
            "Preferiresti Marocco o Kenya come prima esperienza dopo il diploma?",
            "Quanto pesa avere solo coetanei 18-21 rispetto a gruppi misti 18-35?",
            "Qual e il budget massimo che tu o la tua famiglia ritenete sensato?",
        ],
        parent_interview_questions=[
            "Qual e la sua principale preoccupazione quando suo figlio parte dopo la maturita?",
            "Quanto conta la copertura legale di un'agenzia italiana come Picus Travel?",
            "Preferirebbe una quota tutto-chiaro invece della cassa comune sul posto?",
            "Come valuta una regola esplicita su zero alcol e uso ridotto dello smartphone?",
            "Quale cifra ritiene adeguata per un'esperienza formativa strutturata di 10 giorni?",
        ],
    )
    mock_client.beta.chat.completions.parse.return_value = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(parsed=payload))]
    )

    generate_validation_kit(
        fact_sheet_md=Path("docs/competitor_fact_sheet.md"),
        matrix_md=Path("docs/final_white_space_matrix.md"),
        output_md=out_md,
        llm_client=mock_client,
    )
    text = out_md.read_text(encoding="utf-8")
    assert "Picus Travel" in text
    assert "10-Question Discovery Interview Script" in text
    assert "Part B: 5 Questions for Parents" in text
