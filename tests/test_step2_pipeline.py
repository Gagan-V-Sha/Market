"""Offline unit tests for scripts/step2_collect_and_extract.py."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from schemas.models import CompetitorExtractionPayload, PriceRangeEUR
from scripts.step2_collect_and_extract import (
    ALLOWED_PASS_IDS,
    fetch_domain_markdown_pages,
    html_to_clean_markdown,
    load_completed_manual_profiles,
    preflight_llm_server,
    run_step2_pipeline,
    select_candidate_links,
)


def test_allowed_pass_ids_excludes_manual_and_blocked_domains() -> None:
    assert ALLOWED_PASS_IDS == {"utravel", "vibemakers", "sivola", "avventure_nel_mondo"}


def test_fetch_refuses_non_pass_competitor(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="not in ALLOWED_PASS_IDS"):
        fetch_domain_markdown_pages(
            competitor={"id": "weroad", "name": "WeRoad", "base_url": "https://www.weroad.it"},
            defaults={"request_delay_seconds": 2.5},
            tmp_dir=tmp_path,
            sleep_fn=lambda _: None,
        )


def test_select_candidate_links_filters_auth_and_external_links() -> None:
    html = """
    <html><body>
      <a href="/login">Login</a>
      <a href="/viaggi-giovani">Viaggi Giovani</a>
      <a href="/faq">FAQ e Sicurezza</a>
      <a href="https://evil.com/phish">External</a>
      <a href="/files/brochure.pdf">Brochure</a>
    </body></html>
    """
    links = select_candidate_links(html, "https://www.utravel.it/", max_pages=5)
    assert links[0] == "https://www.utravel.it/"
    assert "https://www.utravel.it/viaggi-giovani" in links
    assert "https://www.utravel.it/faq" in links
    assert all("/login" not in u and "evil.com" not in u and ".pdf" not in u for u in links)


def test_html_to_clean_markdown_strips_emails_and_handles() -> None:
    html = """
    <html><body><main>
      <p>Viaggi per giovani 18-25 anni. Scrivi a info@example.it o @coordinator_rossi.</p>
    </main></body></html>
    """
    md = html_to_clean_markdown(html, "https://www.utravel.it/")
    assert "info@example.it" not in md
    assert "@coordinator_rossi" not in md


def test_preflight_llm_server_picks_non_embedding_model(monkeypatch: pytest.MonkeyPatch) -> None:
    mock_resp = MagicMock()
    mock_resp.json.return_value = {
        "data": [
            {"id": "text-embedding-nomic"},
            {"id": "qwen2.5-14b-instruct"},
        ]
    }
    monkeypatch.setattr("scripts.step2_collect_and_extract.requests.get", lambda *a, **kw: mock_resp)
    assert preflight_llm_server("http://localhost:1234/v1") == "qwen2.5-14b-instruct"


def test_preflight_llm_server_errors_cleanly_when_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    import requests as req

    def _fail(*args, **kwargs):
        raise req.ConnectionError("connection refused")

    monkeypatch.setattr("scripts.step2_collect_and_extract.requests.get", _fail)
    with pytest.raises(RuntimeError, match="Developer tab"):
        preflight_llm_server("http://localhost:1234/v1")


def _fake_session() -> MagicMock:
    session = MagicMock()
    session.headers = {}

    def _get(url: str, timeout: float = 15.0):
        resp = MagicMock()
        if url.endswith("/robots.txt"):
            resp.status_code = 200
            resp.text = "User-agent: *\nAllow: /\n"
            resp.headers = {"content-type": "text/plain"}
            return resp
        resp.status_code = 200
        resp.headers = {"content-type": "text/html; charset=utf-8"}
        resp.text = """
        <html><body><main>
          <h1>Viaggi di gruppo giovani</h1>
          <p>Prezzi da 890 EUR per 8 giorni, voli esclusi, cassa comune 150 EUR.</p>
          <a href="/faq">FAQ e Sicurezza</a>
        </main></body></html>
        """
        return resp

    session.get.side_effect = _get
    return session


def _fake_llm_client(should_fail: bool = False) -> MagicMock:
    client = MagicMock()
    payload = CompetitorExtractionPayload(
        target_age_bracket="18-29",
        trip_style_and_vibe="Social adventure group trips",
        price_range_eur=PriceRangeEUR(
            min_eur=890,
            max_eur=1490,
            typical_duration_days=8,
            flights_excluded=True,
            cassa_comune_eur_estimate=150,
            pricing_notes="Flights excluded; local kitty managed on site.",
        ),
        hidden_or_extra_costs=["Flights excluded", "Cassa comune"],
        alcohol_party_positioning="Optional social evenings",
        digital_detox_or_phone_rules="No digital detox rule",
        parent_trust_and_safety_signals=["Licensed Italian operator"],
        notable_gaps_for_18_21_rite_of_passage=["No phone limit", "Mixed older cohorts"],
    )

    def _parse(**kwargs):
        if should_fail:
            raise RuntimeError("LM Studio parse failure")
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(parsed=payload))])

    client.beta.chat.completions.parse.side_effect = _parse
    client.chat.completions.create.side_effect = _parse
    return client


def test_run_step2_pipeline_deletes_tmp_only_on_success(tmp_path: Path) -> None:
    tmp_dir = tmp_path / "tmp_raw"
    out_json = tmp_path / "profiles.json"
    out_md = tmp_path / "fact_sheet.md"
    manual_yaml = tmp_path / "manual.yaml"
    manual_yaml.write_text("manual_competitors: []\n", encoding="utf-8")

    # 1. On failure, tmp_raw MUST NOT be deleted
    with pytest.raises(RuntimeError, match="LM Studio parse failure"):
        run_step2_pipeline(
            config_path=Path("config/competitors.yaml"),
            tmp_dir=tmp_dir,
            output_json=out_json,
            manual_yaml=manual_yaml,
            output_md=out_md,
            session=_fake_session(),
            llm_client=_fake_llm_client(should_fail=True),
            sleep_fn=lambda _: None,
        )
    assert tmp_dir.exists()
    assert not out_json.exists()

    # 2. On success, outputs exist AND tmp_raw is deleted
    profiles = run_step2_pipeline(
        config_path=Path("config/competitors.yaml"),
        tmp_dir=tmp_dir,
        output_json=out_json,
        manual_yaml=manual_yaml,
        output_md=out_md,
        session=_fake_session(),
        llm_client=_fake_llm_client(should_fail=False),
        sleep_fn=lambda _: None,
    )
    assert len(profiles) == 4
    assert out_json.exists()
    assert out_md.exists()
    assert not tmp_dir.exists()


def test_manual_notes_template_loads_only_completed(tmp_path: Path) -> None:
    # Uncompleted entries must be ignored
    incomplete = tmp_path / "incomplete.yaml"
    incomplete.write_text(
        """
manual_competitors:
  - completed: false
    competitor_id: weroad
    competitor_name: "WeRoad"
    category_tier: social_adventure_group
    base_url: "https://www.weroad.it"
""",
        encoding="utf-8",
    )
    assert load_completed_manual_profiles(incomplete) == []

    # Completed entry merges cleanly
    manual = tmp_path / "manual.yaml"
    manual.write_text(
        """
manual_competitors:
  - completed: true
    competitor_id: weroad
    competitor_name: "WeRoad"
    category_tier: social_adventure_group
    base_url: "https://www.weroad.it"
    collection_mode: manual_observation
    source_urls_reviewed: ["https://www.weroad.it/"]
    captured_date: "2026-12-14"
    target_age_bracket: "18-25"
    trip_style_and_vibe: "Social group roadtrips"
    price_range_eur:
      min_eur: 700
      max_eur: 2200
      typical_duration_days: 8
      flights_excluded: true
      cassa_comune_eur_estimate: 250
      pricing_notes: "Flights and cassa comune excluded."
    hidden_or_extra_costs: ["Flights", "Cassa comune"]
    alcohol_party_positioning: "Social nightlife common"
    digital_detox_or_phone_rules: "None"
    parent_trust_and_safety_signals: ["Italian operator registration"]
    notable_gaps_for_18_21_rite_of_passage: ["Social party leaning"]
""",
        encoding="utf-8",
    )
    loaded = load_completed_manual_profiles(manual)
    assert len(loaded) == 1
    assert loaded[0].competitor_id == "weroad"
