"""Pre-crawl German/EU TDM, robots.txt, and access-gate auditor.

Validates config/competitors.yaml compliance constraints (§ 87b UrhG / GDPR),
politely inspects /robots.txt (including Content-Signal and __usage_ai-training
directives), /.well-known/tdmrep.json (§ 44b Abs. 3 UrhG), and lightweight
HEAD/GET headers per target URL, then writes docs/compliance_audit_report.md
and reports/robots_audit.json.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import random
import re
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

import httpx
import yaml
from protego import Protego

DEFAULT_CONFIG_PATH = Path("config/competitors.yaml")
DEFAULT_REPORT_JSON = Path("reports/robots_audit.json")
DEFAULT_REPORT_MD = Path("docs/compliance_audit_report.md")

GATE_PASS = "PASS (Automated Fetch Allowed)"
GATE_MANUAL_ONLY = (
    "MANUAL ONLY (TDM Opt-Out / Disallowed — inspect manually in browser without scraping)"
)
GATE_BLOCKED_OR_TOS = "BLOCKED / REVIEW TOS"

_AI_SIGNAL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Content-Signal", re.compile(r"^\s*content-signal\s*:\s*(.+)$", re.IGNORECASE)),
    (
        "__usage_ai-training",
        re.compile(r"^\s*__usage_ai-training\s*:\s*(.+)$", re.IGNORECASE),
    ),
)
_AUTH_PATH_HINTS = ("/login", "/signin", "/sign-in", "/account", "/wp-admin", "/portal")


@dataclass
class HostPolicyState:
    """Cached per-domain robots.txt and /.well-known/tdmrep.json state."""

    host: str
    scheme: str
    robots_http_status: int | None = None
    robots_txt: str | None = None
    crawl_delay_s: float | None = None
    ai_signals: list[str] = field(default_factory=list)
    ai_signal_opt_out: bool = False
    tdmrep_http_status: int | None = None
    tdmrep_payload: Any = None
    fetch_error: str = ""


@dataclass
class UrlGateResult:
    """Compliance gate outcome for one configured URL."""

    competitor_id: str
    competitor_name: str
    label: str
    url: str
    host: str
    robots_status: str
    tdmrep_status: str
    http_header_status: str
    gate_decision: str
    tos_reminder: str


def load_config(config_path: Path) -> dict[str, Any]:
    """Load and validate German/EU compliance constraints in competitors.yaml."""
    with config_path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if not isinstance(data, dict) or "competitors" not in data:
        raise ValueError(f"Invalid config format in {config_path}")
    validate_compliance_config(data)
    return data


def validate_compliance_config(cfg: dict[str, Any]) -> None:
    """Verify throttling, sampling cap (§ 87b UrhG), and public-only URLs."""
    defaults = cfg.get("defaults") or {}
    delay_s = float(defaults.get("request_delay_seconds", 0.0))
    if delay_s < 2.5:
        raise ValueError(
            f"request_delay_seconds must be >= 2.5s for polite throttling (got {delay_s})."
        )

    max_reviews = int(defaults.get("max_reviews_per_competitor", 0))
    if max_reviews <= 0 or max_reviews > 150:
        raise ValueError(
            f"max_reviews_per_competitor must be between 1 and 150 (got {max_reviews})."
        )

    for comp in cfg.get("competitors", []):
        urls = _collect_target_urls(comp)
        for _, raw_url in [("base_url", str(comp.get("base_url", ""))), *urls]:
            parsed = urlparse(raw_url)
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                raise ValueError(f"Non-public or invalid URL in config: {raw_url}")
            if parsed.username or parsed.password:
                raise ValueError(f"Authenticated URL forbidden in config: {raw_url}")
            lower_path = parsed.path.lower()
            if any(hint in lower_path for hint in _AUTH_PATH_HINTS):
                raise ValueError(f"Auth/private path forbidden in config: {raw_url}")


def extract_robots_ai_signals(robots_txt: str) -> tuple[list[str], bool]:
    """Scan robots.txt for Content-Signal or __usage_ai-training directives."""
    findings: list[str] = []
    opt_out = False

    for raw_line in robots_txt.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        for directive_name, pattern in _AI_SIGNAL_PATTERNS:
            match = pattern.match(line)
            if not match:
                continue
            val = match.group(1).strip()
            findings.append(f"{directive_name}: {val}")
            lower_val = val.lower()
            if directive_name == "Content-Signal" and (
                "ai-train=no" in lower_val or "ai-input=no" in lower_val
            ):
                opt_out = True
            elif directive_name == "__usage_ai-training" and any(
                tok in lower_val for tok in ("no", "disallow", "false", "0")
            ):
                opt_out = True

    return findings, opt_out


def evaluate_robots_text(robots_txt: str, user_agent: str, url: str) -> tuple[bool, float | None]:
    """Return (can_fetch, crawl_delay_s) using Protego."""
    rp = Protego.parse(robots_txt)
    allowed = rp.can_fetch(url, user_agent)
    delay = rp.crawl_delay(user_agent)
    return allowed, float(delay) if delay is not None else None


def check_tdmrep_payload(payload: Any, target_path: str) -> bool:
    """Detect whether a /.well-known/tdmrep.json document reserves TDM rights (§ 44b Abs. 3 UrhG)."""
    if not isinstance(payload, list):
        return False
    norm_path = target_path or "/"
    for rule in payload:
        if not isinstance(rule, dict):
            continue
        reservation = str(rule.get("tdm-reservation", "")).strip()
        if reservation != "1":
            continue
        location = str(rule.get("location", "/")).strip() or "/"
        if location in ("/", "*"):
            return True
        if "*" in location and fnmatch.fnmatch(norm_path, location):
            return True
        if norm_path.startswith(location):
            return True
    return False


def has_header_opt_out(headers: httpx.Headers) -> tuple[bool, str]:
    """Check HTTP headers for TDM-Reservation, X-Robots-Tag, or anti-bot mitigation."""
    tdm_res = headers.get("tdm-reservation", "").strip()
    if tdm_res == "1":
        return True, "HTTP TDM-Reservation: 1"

    x_robots = headers.get("x-robots-tag", "").lower()
    for token in ("noai", "noimageai", "none", "noindex"):
        if token in x_robots:
            return True, f"X-Robots-Tag:{token}"
    return False, ""


def _polite_sleep(
    min_s: float,
    max_s: float,
    sleep_fn: Callable[[float], None],
) -> None:
    if max_s <= 0:
        return
    low = max(0.0, min_s)
    high = max(low, max_s)
    sleep_fn(random.uniform(low, high))


def _collect_target_urls(competitor: dict[str, Any]) -> list[tuple[str, str]]:
    seen: dict[str, list[str]] = {}
    raw_targets = competitor.get("target_urls") or {}
    for key in ("homepage", "youth_18_25", "faq_or_safety", "terms_of_service"):
        val = raw_targets.get(key)
        if val:
            seen.setdefault(str(val), []).append(key)
    for idx, rev_url in enumerate(raw_targets.get("reviews_sources") or []):
        if rev_url:
            seen.setdefault(str(rev_url), []).append(f"reviews_{idx + 1}")
    return [(", ".join(labels), url) for url, labels in seen.items()]


def _fetch_host_policy(
    client: httpx.Client,
    scheme: str,
    host: str,
    user_agent: str,
    delay_range: tuple[float, float],
    sleep_fn: Callable[[float], None],
) -> HostPolicyState:
    state = HostPolicyState(host=host, scheme=scheme)
    origin = f"{scheme}://{host}"

    try:
        r_resp = client.get(f"{origin}/robots.txt", follow_redirects=True)
        state.robots_http_status = r_resp.status_code
        if r_resp.status_code == 200:
            state.robots_txt = r_resp.text
            _, state.crawl_delay_s = evaluate_robots_text(r_resp.text, user_agent, origin + "/")
            state.ai_signals, state.ai_signal_opt_out = extract_robots_ai_signals(r_resp.text)
    except httpx.HTTPError as exc:
        state.fetch_error = f"robots:{type(exc).__name__}"

    _polite_sleep(*delay_range, sleep_fn=sleep_fn)

    try:
        t_resp = client.get(f"{origin}/.well-known/tdmrep.json", follow_redirects=True)
        state.tdmrep_http_status = t_resp.status_code
        if t_resp.status_code == 200:
            state.tdmrep_payload = t_resp.json()
    except (httpx.HTTPError, ValueError):
        pass

    return state


def _tos_reminder_text(competitor_name: str, host: str) -> str:
    return f"Manually review {host} Termini e Condizioni / Privacy Policy before Step 2 ({competitor_name})"


def _evaluate_target_url(
    competitor_id: str,
    competitor_name: str,
    label: str,
    url: str,
    host_state: HostPolicyState,
    client: httpx.Client,
    user_agent: str,
    delay_range: tuple[float, float],
    sleep_fn: Callable[[float], None],
) -> UrlGateResult:
    parsed = urlparse(url)
    path = parsed.path or "/"

    # 1. robots.txt evaluation
    robots_disallowed = False
    if host_state.robots_http_status in (401, 403, 429):
        robots_summary = f"HTTP {host_state.robots_http_status} (blocked)"
    elif host_state.fetch_error:
        robots_summary = host_state.fetch_error
    elif host_state.robots_txt is not None:
        allowed, _ = evaluate_robots_text(host_state.robots_txt, user_agent, url)
        robots_disallowed = not allowed
        parts = ["Disallow" if robots_disallowed else "Allow"]
        if host_state.crawl_delay_s is not None:
            parts.append(f"Crawl-delay:{host_state.crawl_delay_s}s")
        if host_state.ai_signals:
            parts.append("; ".join(host_state.ai_signals[:2]))
        robots_summary = "; ".join(parts)
    else:
        robots_summary = f"HTTP {host_state.robots_http_status or 'N/A'} (no file)"

    # 2. W3C tdmrep.json evaluation
    tdmrep_reserved = False
    if host_state.tdmrep_payload is not None:
        tdmrep_reserved = check_tdmrep_payload(host_state.tdmrep_payload, path)
        tdmrep_summary = "tdm-reservation: 1" if tdmrep_reserved else "Present (no reservation)"
    elif host_state.tdmrep_http_status == 200:
        tdmrep_summary = "HTTP 200 (invalid JSON)"
    else:
        tdmrep_summary = f"HTTP {host_state.tdmrep_http_status or 'N/A'} (none)"

    # 3. Lightweight HEAD (or GET fallback) check
    _polite_sleep(*delay_range, sleep_fn=sleep_fn)
    http_status_code: int | None = None
    header_opt_out = False
    header_summary = ""
    anti_bot_blocked = False

    try:
        resp = client.head(url, follow_redirects=True)
        if resp.status_code in (405, 501):
            _polite_sleep(*delay_range, sleep_fn=sleep_fn)
            resp = client.get(url, follow_redirects=True)
        http_status_code = resp.status_code
        cf_mitigated = resp.headers.get("cf-mitigated", "").lower()
        header_opt_out, reason = has_header_opt_out(resp.headers)
        if http_status_code in (401, 403, 429) or "challenge" in cf_mitigated:
            anti_bot_blocked = True
            header_summary = f"HTTP {http_status_code} (anti-bot/access block)"
        elif header_opt_out:
            header_summary = f"HTTP {http_status_code} ({reason})"
        else:
            header_summary = f"HTTP {http_status_code} (ok)"
    except httpx.HTTPError as exc:
        header_summary = f"Error ({type(exc).__name__})"

    # 4. Gate classification
    if robots_disallowed or host_state.ai_signal_opt_out or tdmrep_reserved or header_opt_out:
        gate = GATE_MANUAL_ONLY
    elif (
        anti_bot_blocked
        or host_state.robots_http_status in (401, 403, 429)
        or http_status_code is None
        or http_status_code >= 400
    ):
        gate = GATE_BLOCKED_OR_TOS
    else:
        gate = GATE_PASS

    return UrlGateResult(
        competitor_id=competitor_id,
        competitor_name=competitor_name,
        label=label,
        url=url,
        host=host_state.host,
        robots_status=robots_summary,
        tdmrep_status=tdmrep_summary,
        http_header_status=header_summary,
        gate_decision=gate,
        tos_reminder=_tos_reminder_text(competitor_name, host_state.host),
    )


def run_audit(
    config_path: Path,
    output_json: Path | None = DEFAULT_REPORT_JSON,
    output_md: Path | None = DEFAULT_REPORT_MD,
    dry_run: bool = False,
    only_ids: set[str] | None = None,
    client: httpx.Client | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> list[UrlGateResult]:
    """Run the pre-crawl TDM & access gate across all configured competitor URLs."""
    cfg = load_config(config_path)
    defaults = cfg.get("defaults", {})
    user_agent = str(defaults.get("user_agent", "PostMaturitaResearchBot/0.1"))
    delay_range = (
        float(defaults.get("request_delay_seconds", 2.5)),
        float(defaults.get("request_delay_max_seconds", 3.5)),
    )
    timeout = float(defaults.get("timeout_s", 15.0))
    competitors = [
        c for c in cfg["competitors"] if not only_ids or c["id"] in only_ids
    ]

    results: list[UrlGateResult] = []
    if dry_run:
        for comp in competitors:
            for label, url in _collect_target_urls(comp):
                host = urlparse(url).netloc
                results.append(
                    UrlGateResult(
                        competitor_id=comp["id"],
                        competitor_name=comp["name"],
                        label=label,
                        url=url,
                        host=host,
                        robots_status="DRY_RUN",
                        tdmrep_status="DRY_RUN",
                        http_header_status="DRY_RUN",
                        gate_decision=GATE_BLOCKED_OR_TOS,
                        tos_reminder=_tos_reminder_text(comp["name"], host),
                    )
                )
    else:
        host_cache: dict[str, HostPolicyState] = {}
        own_client = client is None
        active_client = client or httpx.Client(
            headers={"User-Agent": user_agent},
            timeout=timeout,
        )
        try:
            for comp in competitors:
                for label, url in _collect_target_urls(comp):
                    parsed = urlparse(url)
                    host = parsed.netloc
                    if host not in host_cache:
                        if host_cache:
                            _polite_sleep(*delay_range, sleep_fn=sleep_fn)
                        host_cache[host] = _fetch_host_policy(
                            client=active_client,
                            scheme=parsed.scheme,
                            host=host,
                            user_agent=user_agent,
                            delay_range=delay_range,
                            sleep_fn=sleep_fn,
                        )
                    results.append(
                        _evaluate_target_url(
                            competitor_id=comp["id"],
                            competitor_name=comp["name"],
                            label=label,
                            url=url,
                            host_state=host_cache[host],
                            client=active_client,
                            user_agent=user_agent,
                            delay_range=delay_range,
                            sleep_fn=sleep_fn,
                        )
                    )
        finally:
            if own_client:
                active_client.close()

    if output_json is not None:
        output_json.parent.mkdir(parents=True, exist_ok=True)
        output_json.write_text(
            json.dumps([asdict(r) for r in results], indent=2),
            encoding="utf-8",
        )

    if output_md is not None:
        output_md.parent.mkdir(parents=True, exist_ok=True)
        output_md.write_text(render_markdown_report(results, cfg), encoding="utf-8")

    return results


def _md_cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", " ").strip()


def render_markdown_table(results: list[UrlGateResult]) -> str:
    """Render the Markdown Compliance Gate table."""
    lines = [
        "| Competitor | Target | URL | `robots.txt` & AI Signals | `tdmrep.json` (§ 44b Abs. 3 UrhG) | HTTP Header Check | Compliance Gate | Manual ToS / Privacy Reminder |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for r in results:
        lines.append(
            f"| {_md_cell(r.competitor_name)} | `{_md_cell(r.label)}` | {_md_cell(r.url)} | "
            f"{_md_cell(r.robots_status)} | {_md_cell(r.tdmrep_status)} | "
            f"{_md_cell(r.http_header_status)} | **{_md_cell(r.gate_decision)}** | "
            f"{_md_cell(r.tos_reminder)} |"
        )
    return "\n".join(lines)


def render_markdown_report(results: list[UrlGateResult], cfg: dict[str, Any]) -> str:
    """Render full docs/compliance_audit_report.md report."""
    defaults = cfg.get("defaults", {})
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    pass_count = sum(1 for r in results if r.gate_decision == GATE_PASS)
    manual_count = sum(1 for r in results if r.gate_decision == GATE_MANUAL_ONLY)
    blocked_count = sum(1 for r in results if r.gate_decision == GATE_BLOCKED_OR_TOS)

    sections = [
        "# Pre-Crawl German/EU Compliance Gate Report",
        "",
        f"- **Generated:** {timestamp}",
        f"- **Throttling Verified:** `request_delay_seconds = {defaults.get('request_delay_seconds')}` (>= 2.5s) / max `{defaults.get('request_delay_max_seconds')}`s",
        f"- **Targeted Sampling Cap Verified (§ 87b UrhG):** `max_reviews_per_competitor = {defaults.get('max_reviews_per_competitor')}` (<= 150)",
        f"- **Gate Summary:** `{pass_count}` PASS | `{manual_count}` MANUAL ONLY | `{blocked_count}` BLOCKED / REVIEW TOS",
        "",
        "## Compliance Gate Table",
        "",
        render_markdown_table(results),
        "",
        "## Mandatory Pre-Step-2 Actions",
        "1. Any URL marked **MANUAL ONLY** must not be fetched automatically in Step 2; review it manually in a browser without scraping.",
        "2. Any URL marked **BLOCKED / REVIEW TOS** (e.g., HTTP 403/429 or unreachable) must not be bypassed with proxies, header spoofing, or CAPTCHA solving.",
        "3. Before starting Step 2 on any **PASS** target, manually open that domain's *Termini e Condizioni* and *Privacy Policy* to verify no explicit contractual prohibition against automated extraction applies.",
        "",
    ]
    return "\n".join(sections)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Full TDM, robots.txt, and HTTP access-gate compliance auditor."
    )
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    parser.add_argument("--output-json", type=Path, default=DEFAULT_REPORT_JSON)
    parser.add_argument("--output-md", type=Path, default=DEFAULT_REPORT_MD)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate config and generate template report without network requests.",
    )
    parser.add_argument(
        "--only",
        nargs="*",
        default=None,
        help="Optional competitor IDs to audit.",
    )
    args = parser.parse_args()

    results = run_audit(
        config_path=args.config,
        output_json=args.output_json,
        output_md=args.output_md,
        dry_run=args.dry_run,
        only_ids=set(args.only) if args.only else None,
    )
    print(render_markdown_table(results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
