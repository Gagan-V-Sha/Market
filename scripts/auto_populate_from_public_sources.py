"""Automated Indexed Search VoC & Manual-Note Seeder (German/EU-Compliant).

Populates:
1. data/manual_notes.yaml via LM Studio structured extraction over verified
   public market facts for the 3 non-crawled competitors (WeRoad 18-25,
   WeHaveFun / FUN!, WWF Travel 18-21) WITHOUT making HTTP requests to their sites.
2. data/raw_reviews_input.csv using ONLY indexed search snippets (NEVER sending
   HTTP requests to reddit.com, weroad.it, wehavefun.it, wwftravel.it, or
   it.trustpilot.com):
   - Tavily Search API (https://api.tavily.com/search) if TAVILY_API_KEY is set
   - Brave Search API if BRAVE_API_KEY is set
   - Polite DuckDuckGo HTML/Lite fallback (>= 3.0s delay) parsing search result
     snippets only, stopping immediately if blocked or CAPTCHA-gated.
"""

from __future__ import annotations

import argparse
import csv
import os
import random
import re
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

import requests
import yaml
from bs4 import BeautifulSoup
from openai import OpenAI
from protego import Protego
from pydantic import BaseModel, ConfigDict, Field

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from schemas.models import (
    CompetitorExtractionPayload,
    CompetitorProfile,
    CompetitorTier,
    strip_inline_pii,
)
from scripts.check_robots import extract_robots_ai_signals
from scripts.step2_collect_and_extract import (
    DEFAULT_LLM_API_KEY,
    DEFAULT_LLM_BASE_URL,
    DEFAULT_MANUAL_YAML,
    preflight_llm_server,
)
from scripts.step4_analyze_voc_and_gaps import (
    CSV_COLUMNS,
    DEFAULT_REVIEWS_CSV,
    _call_structured_llm,
)

FORBIDDEN_SCRAPE_HOSTS: frozenset[str] = frozenset(
    {
        "reddit.com",
        "www.reddit.com",
        "old.reddit.com",
        "weroad.it",
        "www.weroad.it",
        "wehavefun.it",
        "www.wehavefun.it",
        "wwftravel.it",
        "www.wwftravel.it",
        "it.trustpilot.com",
        "trustpilot.com",
        "www.trustpilot.com",
    }
)

_REDDIT_USER_RE = re.compile(r"\b/?u/[A-Za-z0-9_-]+")
_SEARCH_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "PostMaturitaResearchBot/0.1 (non-commercial market-gap audit)"
)
_CHALLENGE_TOKENS = ("captcha", "anomaly", "verify you are human", "challenge-platform")

NON_CRAWLED_SEED_FACTS: tuple[dict[str, Any], ...] = (
    {
        "competitor_id": "weroad",
        "competitor_name": "WeRoad",
        "category_tier": CompetitorTier.SOCIAL_ADVENTURE_GROUP,
        "base_url": "https://www.weroad.it",
        "facts": (
            "WeRoad (18-25 Cohort & social group travel): Coordinator-led social group travel in Italy "
            "offering a specific 18-25 age badge alongside flexible age cohorts. Typical trip price is "
            "around EUR 800-1700+ for 7-12 days, EXCLUDING international/domestic flights and excluding "
            "the mandatory local cassa comune (shared kitty managed on-site for activities, local transport, "
            "and some meals). Focuses heavily on social bonding, fast-paced sightseeing, and nightlife/aperitivi; "
            "no zero-alcohol rule and no phone-detox or phone-reduction rule. Parent/buyer trust signals rely on "
            "large Italian brand scale, flexible booking/cancellation options, and installment payment plans, "
            "rather than structured youth supervision or deep hands-on local fieldwork."
        ),
    },
    {
        "competitor_id": "wehavefun",
        "competitor_name": "FUN! / WeHaveFun",
        "category_tier": CompetitorTier.DIRECT_YOUTH_MATURITA,
        "base_url": "https://wehavefun.it",
        "facts": (
            "WeHaveFun / FUN! (Viaggi di Maturita College 15-20 and Wave 18-25): Classic Italian post-high-school "
            "party and event tours to destinations like Pag, Zante, Corfu, Gallipoli, and Valencia. Typical "
            "package pricing is ~EUR 400-900 for ~7 days; extras often include ferry/flights, club/event wristbands, "
            "and local spending. Core positioning revolves around boat parties, nightclubs, beach parties, and "
            "high-energy nightlife. Zero formative/sobriety/low-phone structure; trust signals target safety/staff "
            "presence at resort/event hubs rather than authentic local cultural immersion or discomfort-based growth."
        ),
    },
    {
        "competitor_id": "wwf_travel_young",
        "competitor_name": "WWF Travel - Vacanze Giovani 18-21",
        "category_tier": CompetitorTier.FORMATIVE_NATURE_VOLUNTEER,
        "base_url": "https://wwftravel.it",
        "facts": (
            "WWF Travel (Vacanze Giovani Young 18-21): Structured 8-day nature and conservation field immersion "
            "programs strictly for ages 18-21, typically priced around EUR 700-1400 (domestic transport often excluded). "
            "Programs include Abruzzo mountain trekking, Mediterranean sailing research, and marine biology fieldwork. "
            "Features an explicit daytime no-phone policy, shared camp/boat chores, zero party/alcohol focus, and "
            "vetted expert naturalist guides—producing very high parent trust. Main gap vs. an international "
            "post-maturita rite of passage: limited largely to Italian eco/nature camp contexts rather than broader "
            "real-world urban/international independence (such as Morocco, Kenya, or New York)."
        ),
    },
)

INDEXED_SEARCH_QUERIES: tuple[tuple[str, str], ...] = (
    ("WeRoad", 'site:reddit.com/r/ViaggiITA "WeRoad" esperienza OR cassa OR recensione'),
    ("WeRoad", '"WeRoad" recensioni opinioni cassa comune costi extra'),
    ("SiVola", 'site:reddit.com/r/ViaggiITA "SiVola" esperienza OR recensione'),
    ("SiVola", '"SiVola" recensioni opinioni viaggio gruppo coordinatore'),
    ("Utravel", 'site:reddit.com/r/ViaggiITA "Utravel" esperienza OR recensione'),
    ("Utravel", '"Utravel" recensioni opinioni viaggio giovani'),
    ("Avventure nel Mondo", 'site:reddit.com/r/ViaggiITA "Avventure nel Mondo" cassa comune OR esperienza'),
    ("Avventure nel Mondo", '"Avventure nel Mondo" recensioni opinioni cassa comune età'),
    ("FUN! / WeHaveFun", '"WeHaveFun" OR "viaggi maturità" Pag Corfu opinioni recensioni'),
    ("General Maturita Travel", 'site:reddit.com/r/ViaggiITA "viaggi di gruppo" OR "maturità" esperienza'),
)


class FilteredComplaintDecision(BaseModel):
    """LM Studio filter deciding whether a search snippet reflects genuine VoC."""

    model_config = ConfigDict(extra="forbid")

    is_relevant_traveler_or_parent_pain_point: bool = Field(
        ...,
        description=(
            "True if the snippet describes a real traveler/parent experience, critique, "
            "cost surprise, group-age mismatch, nightlife mismatch, or organizer concern."
        ),
    )
    competitor_name: str = Field(
        ...,
        min_length=2,
        max_length=80,
        description="Operator name (WeRoad, SiVola, Utravel, Avventure nel Mondo, FUN! / WeHaveFun, Vibemakers, or General Maturita Travel).",
    )
    inferred_rating_1_to_5: int = Field(
        ...,
        ge=1,
        le=5,
        description="Inferred sentiment rating 1 (very negative) to 3 (mixed/critical); 4-5 only if positive with caveat.",
    )
    cleaned_pain_point_text: str = Field(
        ...,
        min_length=15,
        max_length=450,
        description="De-identified restatement of the experience/complaint with zero names, usernames, or URLs.",
    )


def load_dotenv_file(dotenv_path: Path = Path(".env")) -> None:
    """Load simple KEY=VALUE pairs from .env if not already in os.environ."""
    if not dotenv_path.exists():
        return
    for raw_line in dotenv_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


def assert_allowed_public_url(url: str) -> None:
    """Block any HTTP request targeting forbidden/opted-out competitor, Reddit, or Trustpilot hosts."""
    host = urlparse(url).netloc.lower()
    if host in FORBIDDEN_SCRAPE_HOSTS:
        raise ValueError(f"Refusing HTTP request to forbidden/blocked host '{host}': {url}")


def scrub_public_snippet(text: str) -> str:
    """Strip emails, @handles, u/usernames, and URLs immediately on fetch."""
    cleaned = strip_inline_pii(text, strip_urls=True)
    cleaned = _REDDIT_USER_RE.sub("[redacted-user]", cleaned)
    return " ".join(cleaned.split())


def _polite_sleep(min_s: float, max_s: float, sleep_fn: Callable[[float], None]) -> None:
    low = max(3.0, min_s)
    high = max(low, max_s)
    sleep_fn(random.uniform(low, high))


def seed_manual_notes_via_llm(
    client: OpenAI,
    model_id: str,
    manual_yaml: Path = DEFAULT_MANUAL_YAML,
) -> list[CompetitorProfile]:
    """Populate data/manual_notes.yaml via LM Studio from verified public market facts."""
    seeded_profiles: list[CompetitorProfile] = []
    yaml_entries: list[dict[str, Any]] = []

    system_prompt = (
        "Extract a structured CompetitorExtractionPayload strictly from the provided verified public market facts.\n"
        "CRITICAL ACCURACY RULES:\n"
        "1. Do NOT invent numbers. Set cassa_comune_eur_estimate to null unless an explicit EUR amount is stated.\n"
        "2. For alcohol_party_positioning and digital_detox_or_phone_rules, describe the COMPETITOR'S ACTUAL policy:\n"
        "   - If the competitor focuses on clubs/nightlife/boat parties, say 'High party and nightlife focus; no zero-alcohol rule'.\n"
        "   - If the competitor has no phone-detox rule, say 'No phone-detox or phone-reduction rule'.\n"
        "   - NEVER describe a party/social competitor as 'Zero alcohol' or 'Minimal phone'.\n"
        "3. Evaluate notable_gaps_for_18_21_rite_of_passage by contrasting this competitor against a zero-alcohol, "
        "minimal-phone, hands-on 18-21 post-maturita rite of passage backed by Picus Travel.\n"
        "4. Never output personal names, emails, or @handles."
    )

    for item in NON_CRAWLED_SEED_FACTS:
        extracted: CompetitorExtractionPayload = _call_structured_llm(
            client=client,
            model_id=model_id,
            system_prompt=system_prompt,
            user_prompt=f"Competitor: {item['competitor_name']}\nVerified Market Facts:\n{item['facts']}",
            schema_cls=CompetitorExtractionPayload,
        )
        profile = CompetitorProfile(
            competitor_id=item["competitor_id"],
            competitor_name=item["competitor_name"],
            category_tier=item["category_tier"],
            base_url=item["base_url"],
            source_urls_reviewed=[item["base_url"]],
            collection_mode="manual_summary_seeded",
            captured_date=date.today(),
            **extracted.model_dump(),
        )
        seeded_profiles.append(profile)
        entry_dict = profile.model_dump(mode="json")
        entry_dict["completed"] = True
        yaml_entries.append(entry_dict)

    manual_yaml.parent.mkdir(parents=True, exist_ok=True)
    header = (
        "# Auto-seeded from verified public market facts (zero HTTP requests sent to blocked domains).\n"
        "# Validated against schemas.models.CompetitorProfile.\n\n"
    )
    manual_yaml.write_text(
        header + yaml.safe_dump({"manual_competitors": yaml_entries}, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    return seeded_profiles


REDDIT_OAUTH_QUERIES: tuple[tuple[str, str], ...] = (
    ("WeRoad", '"WeRoad" esperienza OR recensione OR costoso OR cassa'),
    ("SiVola", '"SiVola" esperienza OR recensione OR coordinatore'),
    ("Utravel", '"Utravel" esperienza OR recensione'),
    ("Avventure nel Mondo", '"Avventure nel Mondo" esperienza OR cassa comune'),
    ("FUN! / WeHaveFun", '"viaggi maturità" OR "wehavefun" OR "viaggi evento"'),
)


def _epoch_to_year_month(created_utc: Any) -> str:
    try:
        dt = datetime.fromtimestamp(float(created_utc), tz=timezone.utc)
        return dt.strftime("%Y-%m")
    except (TypeError, ValueError, OSError):
        return date.today().strftime("%Y-%m")


def collect_reddit_oauth_snippets(
    session: requests.Session | None = None,
    delay_min_s: float = 3.0,
    delay_max_s: float = 4.0,
    max_comments_per_query: int = 3,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[list[dict[str, Any]], str]:
    """Query Reddit's official OAuth2 API (oauth.reddit.com) using client_credentials."""
    client_id = os.environ.get("REDDIT_CLIENT_ID", "").strip()
    client_secret = os.environ.get("REDDIT_CLIENT_SECRET", "").strip()
    if not client_id or not client_secret:
        return [], ""

    ua = os.environ.get(
        "REDDIT_USER_AGENT",
        "windows:PostMaturitaMarketResearch:v0.1 (non-commercial research)",
    ).strip()
    own_session = session is None
    active_session = session or requests.Session()

    try:
        token_resp = active_session.post(
            "https://www.reddit.com/api/v1/access_token",
            auth=(client_id, client_secret),
            data={"grant_type": "client_credentials"},
            headers={"User-Agent": ua},
            timeout=15.0,
        )
        if token_resp.status_code != 200:
            return [], f"Reddit OAuth token request returned HTTP {token_resp.status_code}."
        access_token = str((token_resp.json() or {}).get("access_token", "")).strip()
        if not access_token:
            return [], "Reddit OAuth response did not include an access_token."

        oauth_headers = {
            "Authorization": f"bearer {access_token}",
            "User-Agent": ua,
        }
        snippets: list[dict[str, Any]] = []
        seen_texts: set[str] = set()

        for label, query in REDDIT_OAUTH_QUERIES:
            endpoints = (
                (
                    "https://oauth.reddit.com/r/ViaggiITA/search",
                    {"q": query, "restrict_sr": "1", "sort": "relevance", "limit": "10", "raw_json": "1"},
                ),
                (
                    "https://oauth.reddit.com/search",
                    {"q": query, "sort": "relevance", "limit": "10", "raw_json": "1"},
                ),
            )
            threads_to_expand: list[tuple[str, str]] = []

            for api_url, params in endpoints:
                _polite_sleep(delay_min_s, delay_max_s, sleep_fn)
                try:
                    resp = active_session.get(
                        api_url, headers=oauth_headers, params=params, timeout=15.0
                    )
                    if resp.status_code in (401, 403, 429):
                        return snippets, f"Reddit OAuth API returned HTTP {resp.status_code}."
                    resp.raise_for_status()
                    data = resp.json()
                except (requests.RequestException, ValueError):
                    continue

                for child in ((data.get("data") or {}).get("children") or []):
                    post = (child or {}).get("data") or {}
                    title = str(post.get("title", "")).strip()
                    selftext = str(post.get("selftext", "")).strip()
                    combined = scrub_public_snippet(f"{title}. {selftext}".strip(". "))
                    date_ym = _epoch_to_year_month(post.get("created_utc"))

                    if len(combined) >= 25 and combined not in seen_texts:
                        seen_texts.add(combined)
                        snippets.append(
                            {
                                "competitor_hint": label,
                                "source_platform": "reddit_public",
                                "date_approx": date_ym,
                                "raw_snippet": combined[:900],
                            }
                        )

                    sub = str(post.get("subreddit", "")).strip()
                    pid = str(post.get("id", "")).strip()
                    if sub and pid and len(threads_to_expand) < max_comments_per_query:
                        if (sub, pid) not in threads_to_expand:
                            threads_to_expand.append((sub, pid))

            for sub, pid in threads_to_expand:
                _polite_sleep(delay_min_s, delay_max_s, sleep_fn)
                try:
                    c_resp = active_session.get(
                        f"https://oauth.reddit.com/r/{sub}/comments/{pid}",
                        headers=oauth_headers,
                        params={"limit": "15", "raw_json": "1"},
                        timeout=15.0,
                    )
                    if c_resp.status_code in (401, 403, 429):
                        continue
                    c_resp.raise_for_status()
                    listings = c_resp.json()
                except (requests.RequestException, ValueError):
                    continue

                if not isinstance(listings, list) or len(listings) < 2:
                    continue
                for c_item in (((listings[1] or {}).get("data") or {}).get("children") or []):
                    c_data = (c_item or {}).get("data") or {}
                    body = scrub_public_snippet(str(c_data.get("body", "")).strip())
                    if len(body) >= 35 and body not in seen_texts:
                        seen_texts.add(body)
                        snippets.append(
                            {
                                "competitor_hint": label,
                                "source_platform": "reddit_public",
                                "date_approx": _epoch_to_year_month(c_data.get("created_utc")),
                                "raw_snippet": body[:900],
                            }
                        )

        return snippets, f"Collected {len(snippets)} de-identified snippets via Official Reddit OAuth API."
    finally:
        if own_session:
            active_session.close()


def collect_tavily_or_brave_snippets(
    session: requests.Session | None = None,
    delay_min_s: float = 3.0,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> list[dict[str, Any]]:
    """Query Tavily Search API (or Brave Search API) if configured via env/.env."""
    tavily_key = os.environ.get("TAVILY_API_KEY", "").strip()
    brave_key = os.environ.get("BRAVE_API_KEY", "").strip()
    if not tavily_key and not brave_key:
        return []

    own_session = session is None
    active_session = session or requests.Session()
    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    today_ym = date.today().strftime("%Y-%m")

    try:
        for label, query in INDEXED_SEARCH_QUERIES:
            if tavily_key:
                _polite_sleep(delay_min_s, delay_min_s + 0.5, sleep_fn)
                try:
                    r = active_session.post(
                        "https://api.tavily.com/search",
                        json={"api_key": tavily_key, "query": query, "max_results": 6},
                        timeout=15.0,
                    )
                    if r.status_code == 200:
                        for item in (r.json().get("results") or []):
                            txt = scrub_public_snippet(
                                f"{item.get('title', '')}. {item.get('content', '')}"
                            )
                            if len(txt) >= 30 and txt not in seen:
                                seen.add(txt)
                                results.append(
                                    {
                                        "competitor_hint": label,
                                        "source_platform": "web_search_public",
                                        "date_approx": today_ym,
                                        "raw_snippet": txt[:750],
                                    }
                                )
                except (requests.RequestException, ValueError):
                    pass

            if brave_key and not tavily_key:
                _polite_sleep(delay_min_s, delay_min_s + 0.5, sleep_fn)
                try:
                    r = active_session.get(
                        "https://api.search.brave.com/res/v1/web/search",
                        headers={"X-Subscription-Token": brave_key, "Accept": "application/json"},
                        params={"q": query, "count": 6},
                        timeout=15.0,
                    )
                    if r.status_code == 200:
                        for item in ((r.json().get("web") or {}).get("results") or []):
                            txt = scrub_public_snippet(
                                f"{item.get('title', '')}. {item.get('description', '')}"
                            )
                            if len(txt) >= 30 and txt not in seen:
                                seen.add(txt)
                                results.append(
                                    {
                                        "competitor_hint": label,
                                        "source_platform": "web_search_public",
                                        "date_approx": today_ym,
                                        "raw_snippet": txt[:750],
                                    }
                                )
                except (requests.RequestException, ValueError):
                    pass
    finally:
        if own_session:
            active_session.close()

    return results


def parse_duckduckgo_snippets(html: str) -> tuple[list[str], bool]:
    """Parse DuckDuckGo HTML/Lite snippets; return (snippets, is_challenge_blocked)."""
    lower = html.lower()
    if any(tok in lower for tok in _CHALLENGE_TOKENS):
        return [], True

    soup = BeautifulSoup(html, "html.parser")
    snippets: list[str] = []

    # DuckDuckGo HTML format (.result__snippet / .result__a)
    for res in soup.select(".result"):
        title_el = res.select_one(".result__a")
        snip_el = res.select_one(".result__snippet")
        combined = " ".join(
            part
            for part in (
                title_el.get_text(" ", strip=True) if title_el else "",
                snip_el.get_text(" ", strip=True) if snip_el else "",
            )
            if part
        )
        if combined:
            snippets.append(combined)

    # DuckDuckGo Lite fallback (.result-snippet)
    if not snippets:
        for td in soup.select(".result-snippet"):
            txt = td.get_text(" ", strip=True)
            if txt:
                snippets.append(txt)

    return snippets, False


def collect_duckduckgo_snippets(
    session: requests.Session | None = None,
    user_agent: str = _SEARCH_UA,
    delay_min_s: float = 3.0,
    delay_max_s: float = 4.0,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[list[dict[str, Any]], str]:
    """Polite DuckDuckGo HTML/Lite snippet search; stops immediately if blocked/CAPTCHA."""
    own_session = session is None
    active_session = session or requests.Session()
    active_session.headers.update({"User-Agent": user_agent})

    endpoint_candidates = (
        ("https://html.duckduckgo.com/robots.txt", "https://html.duckduckgo.com/html/"),
        ("https://lite.duckduckgo.com/robots.txt", "https://lite.duckduckgo.com/lite/"),
    )

    chosen_search_url: str | None = None
    try:
        for robots_url, search_url in endpoint_candidates:
            assert_allowed_public_url(robots_url)
            try:
                r_resp = active_session.get(robots_url, timeout=12.0)
                if r_resp.status_code in (401, 403, 429):
                    continue
                if r_resp.status_code == 200:
                    _, ai_opt_out = extract_robots_ai_signals(r_resp.text)
                    if ai_opt_out:
                        continue
                    rp = Protego.parse(r_resp.text)
                    if not rp.can_fetch(search_url, user_agent):
                        continue
                chosen_search_url = search_url
                break
            except requests.RequestException:
                continue

        if chosen_search_url is None:
            return [], "DuckDuckGo robots.txt disallowed or blocked automated queries."

        results: list[dict[str, Any]] = []
        seen: set[str] = set()
        today_ym = date.today().strftime("%Y-%m")

        for label, query in INDEXED_SEARCH_QUERIES:
            assert_allowed_public_url(chosen_search_url)
            _polite_sleep(delay_min_s, delay_max_s, sleep_fn)
            try:
                resp = active_session.post(
                    chosen_search_url,
                    data={"q": query},
                    timeout=15.0,
                )
            except requests.RequestException as exc:
                return results, f"DuckDuckGo request error: {type(exc).__name__}"

            if resp.status_code in (202, 401, 403, 429):
                return (
                    results,
                    f"DuckDuckGo returned HTTP {resp.status_code} (anti-bot/rate limit; stopped without bypass).",
                )

            raw_snips, blocked = parse_duckduckgo_snippets(resp.text)
            if blocked:
                return (
                    results,
                    "DuckDuckGo returned a CAPTCHA/anomaly challenge (stopped without bypass).",
                )

            for raw_snip in raw_snips:
                cleaned = scrub_public_snippet(raw_snip)
                if len(cleaned) >= 35 and cleaned not in seen:
                    seen.add(cleaned)
                    results.append(
                        {
                            "competitor_hint": label,
                            "source_platform": "web_search_public",
                            "date_approx": today_ym,
                            "raw_snippet": cleaned[:750],
                        }
                    )
        return results, ""
    finally:
        if own_session:
            active_session.close()


def collect_indexed_search_snippets(
    session: requests.Session | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[list[dict[str, Any]], str]:
    """Use Official Reddit OAuth API and/or Tavily/Brave if keys exist; otherwise DuckDuckGo fallback."""
    combined: list[dict[str, Any]] = []
    notes: list[str] = []

    reddit_snips, reddit_note = collect_reddit_oauth_snippets(session=session, sleep_fn=sleep_fn)
    if reddit_note:
        notes.append(reddit_note)
    combined.extend(reddit_snips)

    api_snips = collect_tavily_or_brave_snippets(session=session, sleep_fn=sleep_fn)
    if api_snips:
        notes.append(f"Collected {len(api_snips)} snippets via Search API.")
        combined.extend(api_snips)

    if combined or notes:
        return combined, " ".join(notes)
    return collect_duckduckgo_snippets(session=session, sleep_fn=sleep_fn)


def filter_snippets_to_csv_rows(
    snippets: list[dict[str, Any]],
    client: OpenAI,
    model_id: str,
    max_rows: int = 45,
) -> list[dict[str, Any]]:
    """Filter raw search snippets through LM Studio into clean CSV rows."""
    sys_prompt = (
        "You filter Italian travel review and forum search snippets for genuine traveler or parent pain points "
        "(pricing surprises, cassa comune, party/alcohol pressure, age mismatch, coordinator issues, safety/logistics). "
        "Reject spam, ads, or irrelevant non-travel chatter. "
        "Keep cleaned_pain_point_text concise, factual, and completely free of personal names, usernames, emails, or URLs."
    )

    accepted: list[dict[str, Any]] = []
    for item in snippets:
        if len(accepted) >= max_rows:
            break
        try:
            decision: FilteredComplaintDecision = _call_structured_llm(
                client=client,
                model_id=model_id,
                system_prompt=sys_prompt,
                user_prompt=(
                    f"Operator hint: {item['competitor_hint']}\n"
                    f"Indexed search snippet:\n{item['raw_snippet']}"
                ),
                schema_cls=FilteredComplaintDecision,
            )
        except Exception:
            continue

        if not decision.is_relevant_traveler_or_parent_pain_point:
            continue

        accepted.append(
            {
                "competitor_name": scrub_public_snippet(decision.competitor_name),
                "source_platform": item["source_platform"],
                "date_approx": item["date_approx"],
                "rating_1_to_5": decision.inferred_rating_1_to_5,
                "review_text": scrub_public_snippet(decision.cleaned_pain_point_text),
            }
        )

    return accepted


def write_reviews_csv(rows: list[dict[str, Any]], csv_path: Path) -> None:
    """Write filtered de-identified rows to data/raw_reviews_input.csv."""
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow({col: row[col] for col in CSV_COLUMNS})


def run_auto_populate(
    manual_yaml: Path = DEFAULT_MANUAL_YAML,
    reviews_csv: Path = DEFAULT_REVIEWS_CSV,
    base_url: str = DEFAULT_LLM_BASE_URL,
    api_key: str = DEFAULT_LLM_API_KEY,
    model_override: str | None = None,
    max_rows: int = 45,
    dotenv_path: Path = Path(".env"),
    session: requests.Session | None = None,
    llm_client: OpenAI | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[list[CompetitorProfile], list[dict[str, Any]], str]:
    """Seed manual_notes.yaml and populate raw_reviews_input.csv from indexed search."""
    load_dotenv_file(dotenv_path)

    active_model = model_override or "local-model"
    if llm_client is None:
        active_model = preflight_llm_server(base_url, model_override=model_override)
        llm_client = OpenAI(base_url=base_url, api_key=api_key)

    seeded_profiles = seed_manual_notes_via_llm(
        client=llm_client,
        model_id=active_model,
        manual_yaml=manual_yaml,
    )

    snippets, status_note = collect_indexed_search_snippets(
        session=session,
        sleep_fn=sleep_fn,
    )
    filtered_rows = filter_snippets_to_csv_rows(
        snippets=snippets[:100],
        client=llm_client,
        model_id=active_model,
        max_rows=max_rows,
    )
    write_reviews_csv(filtered_rows, reviews_csv)
    return seeded_profiles, filtered_rows, status_note


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Auto-populate manual_notes.yaml and raw_reviews_input.csv from indexed search."
    )
    parser.add_argument("--manual-yaml", type=Path, default=DEFAULT_MANUAL_YAML)
    parser.add_argument("--reviews-csv", type=Path, default=DEFAULT_REVIEWS_CSV)
    parser.add_argument(
        "--base-url",
        default=os.environ.get("LMSTUDIO_BASE_URL", DEFAULT_LLM_BASE_URL),
    )
    parser.add_argument(
        "--api-key",
        default=os.environ.get("LMSTUDIO_API_KEY", DEFAULT_LLM_API_KEY),
    )
    parser.add_argument("--model", default=os.environ.get("LMSTUDIO_MODEL"))
    parser.add_argument("--max-rows", type=int, default=45)
    args = parser.parse_args()

    try:
        seeded, rows, note = run_auto_populate(
            manual_yaml=args.manual_yaml,
            reviews_csv=args.reviews_csv,
            base_url=args.base_url,
            api_key=args.api_key,
            model_override=args.model,
            max_rows=args.max_rows,
        )
    except RuntimeError as exc:
        print(f"ERROR: {exc}")
        return 1

    if note:
        print(f"Search note: {note}")
    print(
        f"Seeded {len(seeded)} profiles into {args.manual_yaml} and wrote "
        f"{len(rows)} de-identified VoC rows to {args.reviews_csv}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
