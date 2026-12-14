"""Offline unit tests for upgraded scripts/check_robots.py TDM & Access Gate."""

from pathlib import Path

import httpx
import pytest

from scripts.check_robots import (
    GATE_BLOCKED_OR_TOS,
    GATE_MANUAL_ONLY,
    GATE_PASS,
    check_tdmrep_payload,
    evaluate_robots_text,
    extract_robots_ai_signals,
    load_config,
    run_audit,
    validate_compliance_config,
)


def test_load_competitors_yaml_has_all_seven_and_passes_guardrails() -> None:
    cfg = load_config(Path("config/competitors.yaml"))
    ids = [c["id"] for c in cfg["competitors"]]
    assert ids == [
        "wehavefun",
        "utravel",
        "vibemakers",
        "weroad",
        "sivola",
        "wwf_travel_young",
        "avventure_nel_mondo",
    ]
    assert cfg["defaults"]["request_delay_seconds"] >= 2.5
    assert cfg["defaults"]["max_reviews_per_competitor"] <= 150


def test_validate_compliance_config_rejects_violations() -> None:
    with pytest.raises(ValueError, match="request_delay_seconds"):
        validate_compliance_config(
            {
                "defaults": {"request_delay_seconds": 1.0, "max_reviews_per_competitor": 100},
                "competitors": [],
            }
        )

    with pytest.raises(ValueError, match="max_reviews_per_competitor"):
        validate_compliance_config(
            {
                "defaults": {"request_delay_seconds": 2.5, "max_reviews_per_competitor": 250},
                "competitors": [],
            }
        )

    with pytest.raises(ValueError, match="Auth/private path"):
        validate_compliance_config(
            {
                "defaults": {"request_delay_seconds": 2.5, "max_reviews_per_competitor": 100},
                "competitors": [
                    {
                        "id": "bad",
                        "name": "Bad",
                        "base_url": "https://example.it",
                        "target_urls": {"homepage": "https://example.it/login"},
                    }
                ],
            }
        )


def test_extract_robots_ai_signals() -> None:
    robots_txt = """
    User-agent: *
    Content-Signal: search=yes, ai-train=no
    __usage_ai-training: no
    Disallow: /admin
    """
    signals, opt_out = extract_robots_ai_signals(robots_txt)
    assert opt_out is True
    assert len(signals) == 2
    assert any("Content-Signal" in s for s in signals)
    assert any("__usage_ai-training" in s for s in signals)


def test_evaluate_robots_text_honors_disallow_and_crawl_delay() -> None:
    robots_txt = """
    User-agent: *
    Crawl-delay: 5
    Disallow: /private/
    Allow: /viaggi-giovani
    """
    allowed, delay = evaluate_robots_text(
        robots_txt, "PostMaturitaResearchBot/0.1", "https://example.it/viaggi-giovani"
    )
    assert allowed is True
    assert delay == 5.0

    blocked, _ = evaluate_robots_text(
        robots_txt, "PostMaturitaResearchBot/0.1", "https://example.it/private/account"
    )
    assert blocked is False


def test_check_tdmrep_payload_detects_reservation() -> None:
    payload = [{"location": "/viaggi-giovani*", "tdm-reservation": 1}]
    assert check_tdmrep_payload(payload, "/viaggi-giovani") is True
    assert check_tdmrep_payload(payload, "/other") is False


def test_run_audit_mocked_transport_classifies_all_gates(tmp_path: Path) -> None:
    cfg_file = tmp_path / "competitors.yaml"
    cfg_file.write_text(
        """
defaults:
  user_agent: "PostMaturitaResearchBot/0.1"
  request_delay_seconds: 2.5
  request_delay_max_seconds: 3.0
  max_reviews_per_competitor: 100
competitors:
  - id: demo
    name: "Demo Travel"
    base_url: "https://demo.it"
    target_urls:
      homepage: "https://demo.it/"
      youth_18_25: "https://demo.it/viaggi-giovani"
      faq_or_safety: "https://demo.it/blocked-faq"
      reviews_sources:
        - "https://it.trustpilot.com/review/demo.it"
""",
        encoding="utf-8",
    )

    def handler(request: httpx.Request) -> httpx.Response:
        host = request.url.host
        path = request.url.path
        if host == "demo.it":
            if path == "/robots.txt":
                return httpx.Response(200, text="User-agent: *\nDisallow: /blocked-faq\n")
            if path == "/.well-known/tdmrep.json":
                return httpx.Response(200, json=[{"location": "/viaggi-giovani", "tdm-reservation": 1}])
            return httpx.Response(200)
        if host == "it.trustpilot.com":
            if path == "/robots.txt":
                return httpx.Response(200, text="User-agent: *\nAllow: /\n")
            if path == "/.well-known/tdmrep.json":
                return httpx.Response(404)
            return httpx.Response(403, headers={"cf-mitigated": "challenge"})
        return httpx.Response(404)

    out_json = tmp_path / "audit.json"
    out_md = tmp_path / "audit.md"

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        results = run_audit(
            config_path=cfg_file,
            output_json=out_json,
            output_md=out_md,
            dry_run=False,
            client=client,
            sleep_fn=lambda _: None,
        )

    gates = {r.label: r.gate_decision for r in results}
    assert gates["homepage"] == GATE_PASS
    assert gates["youth_18_25"] == GATE_MANUAL_ONLY
    assert gates["faq_or_safety"] == GATE_MANUAL_ONLY
    assert gates["reviews_1"] == GATE_BLOCKED_OR_TOS
    assert out_json.exists()
    assert out_md.exists()
    assert "Termini e Condizioni" in out_md.read_text(encoding="utf-8")


def test_dry_run_audit_writes_reports(tmp_path: Path) -> None:
    report_json = tmp_path / "robots_audit.json"
    report_md = tmp_path / "compliance_audit_report.md"
    results = run_audit(
        config_path=Path("config/competitors.yaml"),
        output_json=report_json,
        output_md=report_md,
        dry_run=True,
    )
    assert len(results) == 15
    assert report_json.exists()
    assert report_md.exists()
