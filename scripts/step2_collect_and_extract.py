"""Step 2 Pipeline: Polite public collection + local LM Studio structured extraction.

Fetches only public product, youth, pricing, and FAQ pages from the 4 PASS
domains in docs/compliance_audit_report.md (utravel.it, vibemakers.travel,
sivola.it, viaggiavventurenelmondo.it), saves temporary Markdown into
tmp/raw_pages/, extracts structured CompetitorProfile JSON via LM Studio's
OpenAI-compatible endpoint (http://localhost:1234/v1), writes
data/competitor_profiles.json + docs/competitor_fact_sheet.md, and deletes
tmp/raw_pages/ ONLY after extraction and validation succeed (§ 44b UrhG).
"""

from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urljoin, urlparse

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import requests
import trafilatura
import yaml
from bs4 import BeautifulSoup
from openai import OpenAI
from protego import Protego

from schemas.models import (
    CompetitorExtractionPayload,
    CompetitorProfile,
    CompetitorTier,
    strip_inline_pii,
)
from scripts.check_robots import extract_robots_ai_signals, load_config

DEFAULT_CONFIG_PATH = Path("config/competitors.yaml")
DEFAULT_TMP_DIR = Path("tmp/raw_pages")
DEFAULT_PROFILES_JSON = Path("data/competitor_profiles.json")
DEFAULT_MANUAL_YAML = Path("data/manual_notes.yaml")
DEFAULT_FACT_SHEET_MD = Path("docs/competitor_fact_sheet.md")

DEFAULT_LLM_BASE_URL = "http://localhost:1234/v1"
DEFAULT_LLM_API_KEY = "lm-studio"

ALLOWED_PASS_IDS: frozenset[str] = frozenset(
    {"utravel", "vibemakers", "sivola", "avventure_nel_mondo"}
)
ALLOWED_PASS_HOSTS: frozenset[str] = frozenset(
    {
        "utravel.it",
        "www.utravel.it",
        "vibemakers.travel",
        "www.vibemakers.travel",
        "sivola.it",
        "www.sivola.it",
        "viaggiavventurenelmondo.it",
        "www.viaggiavventurenelmondo.it",
    }
)
FORBIDDEN_HOSTS: frozenset[str] = frozenset(
    {
        "weroad.it",
        "www.weroad.it",
        "wehavefun.it",
        "www.wehavefun.it",
        "wwftravel.it",
        "www.wwftravel.it",
        "it.trustpilot.com",
        "trustpilot.com",
    }
)

_PRIORITY_LINK_KEYWORDS: tuple[tuple[str, int], ...] = (
    ("giovani", 10),
    ("young", 10),
    ("18", 8),
    ("faq", 10),
    ("come-funziona", 10),
    ("come_funziona", 10),
    ("sicurezza", 9),
    ("cassa", 9),
    ("prezzi", 8),
    ("inclus", 8),
    ("volunteer", 8),
    ("chi-siamo", 7),
    ("about", 6),
    ("viaggi", 5),
    ("partenze", 5),
    ("experience", 5),
)
_SKIP_LINK_SUBSTRINGS = (
    "/login",
    "/signin",
    "/sign-in",
    "/account",
    "/cart",
    "/checkout",
    "/wp-admin",
    "/wp-login",
    "mailto:",
    "tel:",
    "javascript:",
    ".pdf",
    ".jpg",
    ".jpeg",
    ".png",
    ".svg",
    ".webp",
    ".zip",
)

_SYSTEM_PROMPT = """You are a competitive intelligence analyst evaluating Italian group travel operators for a post-maturita (ages 18-21) zero-alcohol, low-phone, real-world rite-of-passage venture.

Extract accurate, factual insights ONLY from the provided public Markdown pages.
Rules:
1. If a detail (e.g., min/max EUR price, cassa comune, phone rules) is not explicitly stated in the text, set numeric fields to null or state "Not explicitly specified in sampled pages". Never invent numbers.
2. NEVER output personal names, trip coordinator names, usernames, emails, or @handles.
3. For notable_gaps_for_18_21_rite_of_passage, evaluate how the operator differs from a zero-alcohol, minimal-phone, hands-on, out-of-comfort-zone formative trip for 18-21-year-olds (and how parents would view safety/structure).
"""


def preflight_llm_server(
    base_url: str,
    model_override: str | None = None,
    timeout_s: float = 5.0,
) -> str:
    """Verify LM Studio (or OpenAI-compatible server) is reachable and return model ID."""
    models_url = f"{base_url.rstrip('/')}/models"
    try:
        resp = requests.get(models_url, timeout=timeout_s)
        resp.raise_for_status()
        payload = resp.json()
    except (requests.RequestException, ValueError) as exc:
        raise RuntimeError(
            f"Local LLM server unreachable at {models_url} ({exc}). "
            "Please start LM Studio, load an Instruct model (e.g., Qwen2.5-7B/14B-Instruct), "
            "and enable the local server in LM Studio's Developer tab before re-running."
        ) from exc

    models = [
        str(m.get("id", "")).strip()
        for m in (payload.get("data") or [])
        if isinstance(m, dict) and m.get("id")
    ]
    if model_override:
        if models and model_override not in models:
            raise RuntimeError(
                f"Requested model '{model_override}' is not loaded at {models_url}. "
                f"Loaded models: {', '.join(models)}"
            )
        return model_override

    non_embed = [m for m in models if "embed" not in m.lower()]
    if non_embed:
        return non_embed[0]
    if models:
        return models[0]
    raise RuntimeError(
        f"Server responded at {models_url}, but no model is currently loaded. "
        "Load a model in LM Studio's Developer tab and start the server."
    )


def _assert_pass_url(url: str) -> None:
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    if host in FORBIDDEN_HOSTS or host not in ALLOWED_PASS_HOSTS:
        raise ValueError(
            f"Refusing non-PASS or blocked host '{host}' in Step 2 automation: {url}"
        )


def _polite_sleep(
    min_s: float,
    max_s: float,
    sleep_fn: Callable[[float], None],
) -> None:
    low = max(2.5, min_s)
    high = max(low, max_s)
    sleep_fn(random.uniform(low, high))


def _fetch_robots_checker(
    session: requests.Session,
    base_url: str,
    user_agent: str,
    timeout_s: float,
) -> Protego:
    origin = f"{urlparse(base_url).scheme}://{urlparse(base_url).netloc}"
    resp = session.get(f"{origin}/robots.txt", timeout=timeout_s)
    if resp.status_code in (401, 403, 429):
        raise RuntimeError(f"robots.txt returned HTTP {resp.status_code} on {origin}; aborting.")
    if resp.status_code == 200:
        _, ai_opt_out = extract_robots_ai_signals(resp.text)
        if ai_opt_out:
            raise RuntimeError(f"robots.txt on {origin} now signals AI/TDM opt-out; aborting.")
        return Protego.parse(resp.text)
    return Protego.parse("")


def select_candidate_links(
    homepage_html: str,
    base_url: str,
    max_pages: int = 5,
) -> list[str]:
    """Discover up to max_pages public product/youth/pricing/FAQ links on the same host."""
    base_parsed = urlparse(base_url)
    base_host = base_parsed.netloc.lower()
    homepage_norm = f"{base_parsed.scheme}://{base_host}/"

    soup = BeautifulSoup(homepage_html, "html.parser")
    scored: dict[str, int] = {}

    for tag in soup.find_all("a", href=True):
        href = str(tag["href"]).strip()
        if not href or href.startswith("#"):
            continue
        lower_href = href.lower()
        if any(skip in lower_href for skip in _SKIP_LINK_SUBSTRINGS):
            continue

        resolved = urljoin(homepage_norm, href)
        parsed = urlparse(resolved)
        if parsed.scheme not in ("http", "https"):
            continue
        if parsed.netloc.lower() != base_host:
            continue

        clean_url = f"{parsed.scheme}://{parsed.netloc}{parsed.path or '/'}"
        if clean_url.rstrip("/") == homepage_norm.rstrip("/"):
            continue

        anchor_text = tag.get_text(" ", strip=True).lower()
        haystack = f"{parsed.path.lower()} {anchor_text}"
        score = sum(pts for kw, pts in _PRIORITY_LINK_KEYWORDS if kw in haystack)
        if score > 0:
            scored[clean_url] = max(scored.get(clean_url, 0), score)

    ranked = sorted(scored.items(), key=lambda item: (-item[1], len(item[0])))
    selected = [homepage_norm]
    for url, _ in ranked:
        if len(selected) >= max_pages:
            break
        selected.append(url)
    return selected


def html_to_clean_markdown(html: str, url: str) -> str:
    """Convert HTML to clean de-identified Markdown using trafilatura + BeautifulSoup fallback."""
    extracted = trafilatura.extract(
        html,
        url=url,
        output_format="markdown",
        include_comments=False,
        include_tables=True,
    )
    if not extracted:
        soup = BeautifulSoup(html, "html.parser")
        for noisy in soup(["script", "style", "noscript", "svg"]):
            noisy.decompose()
        lines = [
            ln.strip()
            for ln in soup.get_text("\n").splitlines()
            if ln.strip()
        ]
        extracted = "\n\n".join(lines[:150])
    return strip_inline_pii(extracted or "")


def fetch_domain_markdown_pages(
    competitor: dict[str, Any],
    defaults: dict[str, Any],
    tmp_dir: Path,
    max_pages: int = 5,
    session: requests.Session | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[list[Path], list[str]]:
    """Fetch up to max_pages allowed public URLs for one PASS competitor into tmp_dir."""
    comp_id = str(competitor["id"])
    if comp_id not in ALLOWED_PASS_IDS:
        raise ValueError(f"Competitor '{comp_id}' is not in ALLOWED_PASS_IDS.")

    base_url = str(competitor["base_url"]).rstrip("/") + "/"
    _assert_pass_url(base_url)

    user_agent = str(defaults.get("user_agent", "PostMaturitaResearchBot/0.1"))
    delay_min = max(2.5, float(defaults.get("request_delay_seconds", 2.5)))
    delay_max = max(delay_min, float(defaults.get("request_delay_max_seconds", 3.5)))
    timeout_s = float(defaults.get("timeout_s", 15.0))

    own_session = session is None
    active_session = session or requests.Session()
    active_session.headers.update({"User-Agent": user_agent})

    saved_paths: list[Path] = []
    reviewed_urls: list[str] = []
    comp_tmp_dir = tmp_dir / comp_id
    comp_tmp_dir.mkdir(parents=True, exist_ok=True)

    try:
        rp = _fetch_robots_checker(active_session, base_url, user_agent, timeout_s)
        _polite_sleep(delay_min, delay_max, sleep_fn)

        if not rp.can_fetch(base_url, user_agent):
            raise RuntimeError(f"robots.txt disallows homepage {base_url}")

        home_resp = active_session.get(base_url, timeout=timeout_s)
        if home_resp.status_code in (401, 403, 429):
            raise RuntimeError(f"HTTP {home_resp.status_code} on {base_url} (do not bypass).")
        home_resp.raise_for_status()

        candidate_urls = select_candidate_links(home_resp.text, base_url, max_pages=max_pages)
        # Ensure configured youth_18_25 URL is included if distinct and allowed
        youth_url = (competitor.get("target_urls") or {}).get("youth_18_25")
        if youth_url and str(youth_url) not in candidate_urls and len(candidate_urls) < max_pages:
            candidate_urls.append(str(youth_url))

        for idx, page_url in enumerate(candidate_urls[:max_pages], start=1):
            _assert_pass_url(page_url)
            if not rp.can_fetch(page_url, user_agent):
                continue

            if idx == 1 and page_url.rstrip("/") == base_url.rstrip("/"):
                page_html = home_resp.text
            else:
                _polite_sleep(delay_min, delay_max, sleep_fn)
                resp = active_session.get(page_url, timeout=timeout_s)
                if resp.status_code in (401, 403, 429, 404):
                    continue
                if "text/html" not in resp.headers.get("content-type", "").lower():
                    continue
                page_html = resp.text

            md_text = html_to_clean_markdown(page_html, page_url)
            if not md_text.strip():
                continue
            out_file = comp_tmp_dir / f"page_{idx:02d}.md"
            out_file.write_text(f"# Source: {page_url}\n\n{md_text}\n", encoding="utf-8")
            saved_paths.append(out_file)
            reviewed_urls.append(page_url)
    finally:
        if own_session:
            active_session.close()

    if not saved_paths:
        raise RuntimeError(f"No readable public Markdown pages collected for {comp_id}.")
    return saved_paths, reviewed_urls


def extract_profile_with_llm(
    competitor: dict[str, Any],
    markdown_files: list[Path],
    reviewed_urls: list[str],
    client: OpenAI,
    model_id: str,
    max_chars: int = 24000,
) -> CompetitorProfile:
    """Read temp Markdown files and extract validated CompetitorProfile via LM Studio."""
    chunks: list[str] = []
    remaining = max_chars
    for path in markdown_files:
        text = path.read_text(encoding="utf-8")
        if remaining <= 0:
            break
        snippet = text[:remaining]
        chunks.append(snippet)
        remaining -= len(snippet)

    combined_md = "\n\n---\n\n".join(chunks)
    user_prompt = (
        f"Competitor: {competitor['name']} ({competitor['base_url']})\n"
        f"Tier: {competitor['tier']}\n\n"
        "Analyze the public website Markdown below and extract the structured profile:\n\n"
        f"{combined_md}"
    )

    extracted: CompetitorExtractionPayload
    try:
        completion = client.beta.chat.completions.parse(
            model=model_id,
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            response_format=CompetitorExtractionPayload,
            temperature=0.1,
        )
        parsed = completion.choices[0].message.parsed
        if parsed is None:
            raise ValueError("Empty parsed payload from beta.chat.completions.parse")
        extracted = parsed
    except Exception:
        schema = CompetitorExtractionPayload.model_json_schema()
        resp = client.chat.completions.create(
            model=model_id,
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            response_format={
                "type": "json_schema",
                "json_schema": {
                    "name": "CompetitorExtractionPayload",
                    "strict": True,
                    "schema": schema,
                },
            },
            temperature=0.1,
        )
        raw_json = resp.choices[0].message.content or ""
        extracted = CompetitorExtractionPayload.model_validate_json(raw_json)

    return CompetitorProfile(
        competitor_id=competitor["id"],
        competitor_name=competitor["name"],
        category_tier=CompetitorTier(competitor["tier"]),
        base_url=competitor["base_url"],
        source_urls_reviewed=reviewed_urls,
        collection_mode="automated_pass",
        captured_date=date.today(),
        **extracted.model_dump(),
    )


def load_completed_manual_profiles(manual_yaml_path: Path) -> list[CompetitorProfile]:
    """Load validated CompetitorProfile entries marked `completed: true` from manual_notes.yaml."""
    if not manual_yaml_path.exists():
        return []
    raw = yaml.safe_load(manual_yaml_path.read_text(encoding="utf-8")) or {}
    profiles: list[CompetitorProfile] = []
    for entry in raw.get("manual_competitors") or []:
        if not isinstance(entry, dict) or not entry.get("completed"):
            continue
        cleaned = {k: v for k, v in entry.items() if k != "completed"}
        profiles.append(CompetitorProfile(**cleaned))
    return profiles


def _format_price(profile: CompetitorProfile) -> str:
    pr = profile.price_range_eur
    if pr.min_eur is not None and pr.max_eur is not None:
        base = f"EUR {pr.min_eur}-{pr.max_eur}"
    elif pr.min_eur is not None:
        base = f"from EUR {pr.min_eur}"
    else:
        base = "Unstated"
    if pr.typical_duration_days:
        base += f" ({pr.typical_duration_days}d)"
    if pr.cassa_comune_eur_estimate is not None:
        base += f" + ~EUR {pr.cassa_comune_eur_estimate} cassa comune"
    return base


def _md_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ").strip()


def render_fact_sheet_markdown(profiles: list[CompetitorProfile]) -> str:
    """Render docs/competitor_fact_sheet.md comparison table."""
    lines = [
        "# Italian Youth Travel Competitor Fact Sheet (Step 2)",
        "",
        f"- **Profiles Included:** {len(profiles)}",
        "- **Compliance:** Zero-PII structured JSON extracted from PASS domains (plus completed manual browser observations).",
        "",
        "| Competitor | Tier | Source | Target Age | Trip Style & Vibe | Price & Duration | Hidden / Extra Costs | Alcohol & Party Positioning | Phone / Digital Detox Rules | Parent Trust & Safety Signals | Gaps for 18-21 Rite of Passage |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for p in profiles:
        extras = "; ".join(p.hidden_or_extra_costs) or "None specified"
        trust = "; ".join(p.parent_trust_and_safety_signals) or "None specified"
        gaps = "; ".join(p.notable_gaps_for_18_21_rite_of_passage) or "None specified"
        lines.append(
            f"| **{_md_cell(p.competitor_name)}** | `{p.category_tier.value}` | `{p.collection_mode}` | "
            f"{_md_cell(p.target_age_bracket)} | {_md_cell(p.trip_style_and_vibe)} | "
            f"{_md_cell(_format_price(p))} | {_md_cell(extras)} | "
            f"{_md_cell(p.alcohol_party_positioning)} | {_md_cell(p.digital_detox_or_phone_rules)} | "
            f"{_md_cell(trust)} | {_md_cell(gaps)} |"
        )
    lines.append("")
    return "\n".join(lines)


def run_step2_pipeline(
    config_path: Path = DEFAULT_CONFIG_PATH,
    tmp_dir: Path = DEFAULT_TMP_DIR,
    output_json: Path = DEFAULT_PROFILES_JSON,
    manual_yaml: Path = DEFAULT_MANUAL_YAML,
    output_md: Path = DEFAULT_FACT_SHEET_MD,
    base_url: str = DEFAULT_LLM_BASE_URL,
    api_key: str = DEFAULT_LLM_API_KEY,
    model_override: str | None = None,
    max_pages_per_domain: int = 5,
    merge_manual_only: bool = False,
    session: requests.Session | None = None,
    llm_client: OpenAI | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> list[CompetitorProfile]:
    """Execute Step 2 end-to-end with conditional raw text cleanup."""
    if merge_manual_only:
        existing: list[CompetitorProfile] = []
        if output_json.exists():
            raw_list = json.loads(output_json.read_text(encoding="utf-8"))
            existing = [CompetitorProfile(**item) for item in raw_list]
        by_id = {p.competitor_id: p for p in existing}
        for m in load_completed_manual_profiles(manual_yaml):
            by_id[m.competitor_id] = m
        merged = list(by_id.values())
        output_md.parent.mkdir(parents=True, exist_ok=True)
        output_md.write_text(render_fact_sheet_markdown(merged), encoding="utf-8")
        return merged

    cfg = load_config(config_path)
    defaults = cfg.get("defaults", {})
    pass_competitors = [c for c in cfg["competitors"] if c["id"] in ALLOWED_PASS_IDS]

    active_model = model_override
    if llm_client is None:
        active_model = preflight_llm_server(base_url, model_override=model_override)
        llm_client = OpenAI(base_url=base_url, api_key=api_key)
    elif not active_model:
        active_model = "mock-model"

    tmp_dir.mkdir(parents=True, exist_ok=True)
    extracted_profiles: list[CompetitorProfile] = []

    for comp in pass_competitors:
        md_files, reviewed_urls = fetch_domain_markdown_pages(
            competitor=comp,
            defaults=defaults,
            tmp_dir=tmp_dir,
            max_pages=max_pages_per_domain,
            session=session,
            sleep_fn=sleep_fn,
        )
        profile = extract_profile_with_llm(
            competitor=comp,
            markdown_files=md_files,
            reviewed_urls=reviewed_urls,
            client=llm_client,
            model_id=active_model,
        )
        extracted_profiles.append(profile)

    # Persist validated automated JSON first
    output_json.parent.mkdir(parents=True, exist_ok=True)
    serialized = [p.model_dump(mode="json") for p in extracted_profiles]
    output_json.write_text(json.dumps(serialized, indent=2), encoding="utf-8")

    # Merge any completed manual entries when building docs/competitor_fact_sheet.md
    combined = list(extracted_profiles) + load_completed_manual_profiles(manual_yaml)
    output_md.parent.mkdir(parents=True, exist_ok=True)
    output_md.write_text(render_fact_sheet_markdown(combined), encoding="utf-8")

    # § 44b Abs. 2 UrhG: Delete tmp/raw_pages/ ONLY after outputs are written and validated
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir)

    return combined


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Step 2: Polite PASS-domain collection & local LM Studio extraction."
    )
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    parser.add_argument("--tmp-dir", type=Path, default=DEFAULT_TMP_DIR)
    parser.add_argument("--output-json", type=Path, default=DEFAULT_PROFILES_JSON)
    parser.add_argument("--manual-yaml", type=Path, default=DEFAULT_MANUAL_YAML)
    parser.add_argument("--output-md", type=Path, default=DEFAULT_FACT_SHEET_MD)
    parser.add_argument(
        "--base-url",
        default=os.environ.get("LMSTUDIO_BASE_URL", DEFAULT_LLM_BASE_URL),
    )
    parser.add_argument(
        "--api-key",
        default=os.environ.get("LMSTUDIO_API_KEY", DEFAULT_LLM_API_KEY),
    )
    parser.add_argument(
        "--model",
        default=os.environ.get("LMSTUDIO_MODEL"),
    )
    parser.add_argument("--max-pages", type=int, default=5)
    parser.add_argument(
        "--merge-manual-only",
        action="store_true",
        help="Regenerate docs/competitor_fact_sheet.md by merging completed data/manual_notes.yaml entries.",
    )
    args = parser.parse_args()

    try:
        profiles = run_step2_pipeline(
            config_path=args.config,
            tmp_dir=args.tmp_dir,
            output_json=args.output_json,
            manual_yaml=args.manual_yaml,
            output_md=args.output_md,
            base_url=args.base_url,
            api_key=args.api_key,
            model_override=args.model,
            max_pages_per_domain=args.max_pages,
            merge_manual_only=args.merge_manual_only,
        )
    except RuntimeError as exc:
        print(f"ERROR: {exc}")
        return 1

    print(render_fact_sheet_markdown(profiles))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
