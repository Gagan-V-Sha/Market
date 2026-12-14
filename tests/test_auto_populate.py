"""Offline unit tests for upgraded indexed-search scripts/auto_populate_from_public_sources.py."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from schemas.models import CompetitorExtractionPayload, PriceRangeEUR
from scripts.auto_populate_from_public_sources import (
    FilteredComplaintDecision,
    assert_allowed_public_url,
    collect_duckduckgo_snippets,
    collect_reddit_oauth_snippets,
    parse_duckduckgo_snippets,
    run_auto_populate,
    scrub_public_snippet,
)


@pytest.mark.parametrize(
    "blocked_url",
    [
        "https://www.reddit.com/r/ViaggiITA/search.json",
        "https://reddit.com/search.json",
        "https://www.weroad.it/viaggi",
        "https://wehavefun.it/",
        "https://wwftravel.it/vacanzeragazzi/young/",
        "https://it.trustpilot.com/review/weroad.it",
    ],
)
def test_assert_allowed_public_url_blocks_reddit_and_forbidden_domains(blocked_url: str) -> None:
    with pytest.raises(ValueError, match="forbidden/blocked host"):
        assert_allowed_public_url(blocked_url)


def test_scrub_public_snippet_removes_reddit_users_emails_handles_and_urls() -> None:
    raw = "Posted by u/mario_rossi (email test@mail.it, @travel_guru) see https://www.reddit.com/r/ViaggiITA/123"
    cleaned = scrub_public_snippet(raw)
    assert "mario_rossi" not in cleaned
    assert "test@mail.it" not in cleaned
    assert "@travel_guru" not in cleaned
    assert "https://www.reddit.com" not in cleaned


def test_parse_duckduckgo_snippets_and_detects_challenge() -> None:
    html = """
    <html><body>
      <div class="result">
        <a class="result__a" href="https://example.com">WeRoad esperienza su ViaggiITA</a>
        <div class="result__snippet">Troppi costi extra tra volo e cassa comune rispetto al prezzo base.</div>
      </div>
    </body></html>
    """
    snips, blocked = parse_duckduckgo_snippets(html)
    assert blocked is False
    assert len(snips) == 1
    assert "cassa comune" in snips[0]

    _, challenge_blocked = parse_duckduckgo_snippets("<html>Please solve CAPTCHA to continue</html>")
    assert challenge_blocked is True


def test_collect_duckduckgo_snippets_stops_on_202_or_challenge() -> None:
    mock_session = MagicMock()
    mock_session.headers = {}

    def _get(url: str, timeout: float = 12.0):
        r = MagicMock()
        r.status_code = 200
        r.text = "User-agent: *\nAllow: /\n"
        return r

    def _post(url: str, data=None, timeout: float = 15.0):
        r = MagicMock()
        r.status_code = 202
        r.text = "anomaly detected"
        return r

    mock_session.get.side_effect = _get
    mock_session.post.side_effect = _post

    snips, note = collect_duckduckgo_snippets(session=mock_session, sleep_fn=lambda _: None)
    assert snips == []
    assert "202" in note


def test_run_auto_populate_uses_duckduckgo_snippets_and_seeds_manual(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    monkeypatch.delenv("BRAVE_API_KEY", raising=False)

    manual_yaml = tmp_path / "manual_notes.yaml"
    reviews_csv = tmp_path / "raw_reviews_input.csv"

    mock_session = MagicMock()
    mock_session.headers = {}

    def _get(url: str, timeout: float = 12.0):
        r = MagicMock()
        r.status_code = 200
        r.text = "User-agent: *\nAllow: /\n"
        return r

    def _post(url: str, data=None, timeout: float = 15.0):
        r = MagicMock()
        r.status_code = 200
        r.text = """
        <div class="result">
          <a class="result__a">WeRoad recensione ViaggiITA</a>
          <div class="result__snippet">La cassa comune e i voli esclusi hanno raddoppiato il budget iniziale di u/luca99.</div>
        </div>
        """
        return r

    mock_session.get.side_effect = _get
    mock_session.post.side_effect = _post

    mock_client = MagicMock()

    def _parse(**kwargs):
        schema = kwargs["response_format"]
        if schema is CompetitorExtractionPayload:
            parsed = CompetitorExtractionPayload(
                target_age_bracket="18-25",
                trip_style_and_vibe="Social group travel",
                price_range_eur=PriceRangeEUR(
                    min_eur=800,
                    max_eur=1700,
                    typical_duration_days=7,
                    flights_excluded=True,
                    cassa_comune_eur_estimate=None,
                    pricing_notes="Flights and cassa comune excluded.",
                ),
                hidden_or_extra_costs=["Flights", "Cassa comune"],
                alcohol_party_positioning="High party and nightlife focus; no zero-alcohol rule",
                digital_detox_or_phone_rules="No phone-detox or phone-reduction rule",
                parent_trust_and_safety_signals=["Italian brand scale"],
                notable_gaps_for_18_21_rite_of_passage=["No zero-alcohol or phone rules"],
            )
        else:
            parsed = FilteredComplaintDecision(
                is_relevant_traveler_or_parent_pain_point=True,
                competitor_name="WeRoad",
                inferred_rating_1_to_5=2,
                cleaned_pain_point_text="Excluded flights and mandatory cassa comune doubled the initial budget.",
            )
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(parsed=parsed))])

    mock_client.beta.chat.completions.parse.side_effect = _parse

    seeded, rows, note = run_auto_populate(
        manual_yaml=manual_yaml,
        reviews_csv=reviews_csv,
        dotenv_path=tmp_path / ".env",
        session=mock_session,
        llm_client=mock_client,
        sleep_fn=lambda _: None,
    )

    assert note == ""
    assert len(seeded) == 3
    assert len(rows) >= 1
    assert "luca99" not in reviews_csv.read_text(encoding="utf-8")


def test_collect_reddit_oauth_snippets_uses_oauth_endpoint_and_strips_pii(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REDDIT_CLIENT_ID", "dummy-id")
    monkeypatch.setenv("REDDIT_CLIENT_SECRET", "dummy-secret")

    mock_session = MagicMock()

    def _post(url: str, auth=None, data=None, headers=None, timeout: float = 15.0):
        assert url == "https://www.reddit.com/api/v1/access_token"
        r = MagicMock()
        r.status_code = 200
        r.json.return_value = {"access_token": "tok-123"}
        return r

    def _get(url: str, headers=None, params=None, timeout: float = 15.0):
        assert url.startswith("https://oauth.reddit.com/")
        r = MagicMock()
        r.status_code = 200
        if "/comments/" in url:
            r.json.return_value = [
                {},
                {
                    "data": {
                        "children": [
                            {
                                "data": {
                                    "body": "La cassa comune di u/marco_viaggi ha raddoppiato il prezzo su https://reddit.com/x",
                                    "created_utc": 1751328000,
                                }
                            }
                        ]
                    }
                },
            ]
        else:
            r.json.return_value = {
                "data": {
                    "children": [
                        {
                            "data": {
                                "title": "WeRoad recensione",
                                "selftext": "Troppi costi nascosti e zero tempo libero",
                                "subreddit": "ViaggiITA",
                                "id": "p1",
                                "created_utc": 1751328000,
                            }
                        }
                    ]
                }
            }
        return r

    mock_session.post.side_effect = _post
    mock_session.get.side_effect = _get

    snips, note = collect_reddit_oauth_snippets(session=mock_session, sleep_fn=lambda _: None)
    assert len(snips) >= 2
    assert "Official Reddit OAuth API" in note
    combined_text = " ".join(s["raw_snippet"] for s in snips)
    assert "marco_viaggi" not in combined_text
    assert "https://reddit.com" not in combined_text
    assert all(s["date_approx"] == "2025-07" for s in snips)
