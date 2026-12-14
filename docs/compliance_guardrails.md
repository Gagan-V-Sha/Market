# Compliance Guardrails (German & EU Legal Framework)

All data collection, sampling, and local-LLM extraction in this competitive intelligence pipeline **must** adhere to the following non-negotiable technical and legal guardrails.

---

## 1. Public Pages Only — No Access Bypass (§ 202a StGB)
- **Rule:** Access only publicly available, unauthenticated web pages.
- **Prohibited:**
  - Logging into user portals, private WhatsApp/Telegram travel groups, or member-only areas.
  - Bypassing paywalls, rate-limit blocks, WAF challenges, or IP bans.
  - Automated or human-assisted CAPTCHA / anti-bot challenge solving.
- **Action on Block:** If any target returns HTTP `401`, `403`, `429`, or an anti-bot challenge, immediately halt automated requests for that host and record the block in `reports/robots_audit.json`.

## 2. Respect `robots.txt` & TDM Opt-Outs (§ 44b UrhG / EU DSM Directive Art. 4)
- **Rule:** Under German copyright law (**§ 44b UrhG**, implementing Art. 4 of the EU Digital Single Market Directive), commercial Text and Data Mining (TDM) is only permitted on lawfully accessible works **where the rightsholder has not reserved usage rights** in machine-readable form.
- **Technical Enforcement:**
  - Before fetching any content page, `scripts/check_robots.py` must inspect:
    1. `/robots.txt` (`Allow` / `Disallow` rules for our `User-Agent` and `*`, plus `Crawl-delay`).
    2. `/.well-known/tdmrep.json` (W3C TDM Reservation Protocol).
    3. HTTP response headers (`TDM-Reservation`, `TDM-Policy`, `X-Robots-Tag`) and HTML `<meta name="tdm-reservation" ...>` / `robots` directives.
  - **Hard Stop:** Any URL covered by `Disallow` or an active TDM opt-out (`tdm-reservation: 1` or explicit AI/TDM reservation in `robots.txt`/ToS) is **excluded from automated extraction** and handled exclusively through manual human desk review.

## 3. Zero-PII Ingestion & GDPR Compliance (Art. 5, Art. 6 DSGVO)
- **Rule:** Store **zero personal data** at rest. Competitive intelligence concerns product positioning, pricing, and aggregated customer pain points—never identifiable individuals.
- **Strip at Ingestion (Before Saving to Disk):**
  - Reviewer usernames, display names, real names, initials, and profile URLs/avatars.
  - Trip coordinator names, staff names, email addresses, phone numbers, and social `@handles`.
  - Exact review publication timestamps (keep only coarse `YYYY-QN` quarter buckets) and booking/order IDs.
- **Schema Enforcement:** `schemas/models.py` enforces `ConfigDict(extra="forbid")` and explicitly rejects PII-like keys or embedded email/`@handle` strings.

## 4. Polite Throttling & Targeted Sampling (§ 87b UrhG)
- **Rule:** Under German database maker rights (**§ 87b UrhG**), repeated and systematic extraction of insubstantial parts—or extraction of substantial parts—of a third-party database (such as a review portal or full tour catalog) is restricted.
- **Technical Enforcement:**
  - **Throttling:** Mandatory randomized delay of **2.5–3.5 seconds** between requests (`request_delay_seconds >= 2.5`, `request_delay_max_seconds: 3.5`), strictly single-threaded per domain, using an honest, non-spoofed `User-Agent` identifying the research project.
  - **Targeted Sampling:** Cap review collection at **50–150 recent low-star/critical reviews (1–3 stars)** (`max_reviews_per_competitor <= 150`) per competitor on public sources (e.g., Trustpilot, Google, Reddit) for qualitative gap analysis. Never perform full catalog scraping, historical archive mirroring, or bulk database dumps.

## 5. Ephemeral Staging & Mandatory Cleanup (§ 44b Abs. 2 UrhG)
- **Rule:** Under **§ 44b Abs. 2 UrhG**, copies made for Text and Data Mining may only be retained as long as necessary for the TDM purpose. Raw downloaded HTML, Markdown snapshots, and verbatim review texts must **never** be persisted long-term or committed to version control.
- **Workflow:**
  1. Any temporary raw text is placed solely in `data/raw_tmp/` (gitignored).
  2. Local-LLM / extraction steps convert raw inputs into validated `CompetitorProfile` and `AnonymizedReviewInsight` JSON records.
  3. **Mandatory Cleanup:** Immediately delete all raw HTML, Markdown, and verbatim review text files in `data/raw_tmp/` once structured JSON insights are extracted and validated, verifying that only de-identified structured insights remain.
