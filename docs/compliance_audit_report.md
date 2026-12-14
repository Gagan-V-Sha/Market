# Pre-Crawl German/EU Compliance Gate Report

- **Generated:** 2026-12-14 10:56 UTC
- **Throttling Verified:** `request_delay_seconds = 2.5` (>= 2.5s) / max `3.5`s
- **Targeted Sampling Cap Verified (§ 87b UrhG):** `max_reviews_per_competitor = 120` (<= 150)
- **Gate Summary:** `4` PASS | `8` MANUAL ONLY | `3` BLOCKED / REVIEW TOS

## Compliance Gate Table

| Competitor | Target | URL | `robots.txt` & AI Signals | `tdmrep.json` (§ 44b Abs. 3 UrhG) | HTTP Header Check | Compliance Gate | Manual ToS / Privacy Reminder |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| FUN! / WeHaveFun | `homepage, youth_18_25` | https://wehavefun.it/ | HTTP 403 (blocked) | HTTP 403 (none) | HTTP 403 (anti-bot/access block) | **BLOCKED / REVIEW TOS** | Manually review wehavefun.it Termini e Condizioni / Privacy Policy before Step 2 (FUN! / WeHaveFun) |
| FUN! / WeHaveFun | `reviews_1` | https://it.trustpilot.com/review/wehavefun.it | Disallow | HTTP 404 (none) | HTTP 403 (anti-bot/access block) | **MANUAL ONLY (TDM Opt-Out / Disallowed — inspect manually in browser without scraping)** | Manually review it.trustpilot.com Termini e Condizioni / Privacy Policy before Step 2 (FUN! / WeHaveFun) |
| Utravel | `homepage, youth_18_25` | https://www.utravel.it/ | Allow | HTTP 200 (invalid JSON) | HTTP 200 (ok) | **PASS (Automated Fetch Allowed)** | Manually review www.utravel.it Termini e Condizioni / Privacy Policy before Step 2 (Utravel) |
| Utravel | `reviews_1` | https://it.trustpilot.com/review/utravel.it | Disallow | HTTP 404 (none) | HTTP 403 (anti-bot/access block) | **MANUAL ONLY (TDM Opt-Out / Disallowed — inspect manually in browser without scraping)** | Manually review it.trustpilot.com Termini e Condizioni / Privacy Policy before Step 2 (Utravel) |
| Vibemakers (provisional match for 'Vibesmake') | `homepage, youth_18_25` | https://vibemakers.travel/ | Allow | HTTP 200 (invalid JSON) | HTTP 200 (ok) | **PASS (Automated Fetch Allowed)** | Manually review vibemakers.travel Termini e Condizioni / Privacy Policy before Step 2 (Vibemakers (provisional match for 'Vibesmake')) |
| Vibemakers (provisional match for 'Vibesmake') | `reviews_1` | https://it.trustpilot.com/review/vibemakers.travel | Disallow | HTTP 404 (none) | HTTP 403 (anti-bot/access block) | **MANUAL ONLY (TDM Opt-Out / Disallowed — inspect manually in browser without scraping)** | Manually review it.trustpilot.com Termini e Condizioni / Privacy Policy before Step 2 (Vibemakers (provisional match for 'Vibesmake')) |
| WeRoad | `homepage` | https://www.weroad.it/ | Allow; Content-Signal: ai-train=no, search=yes, ai-input=yes | HTTP 404 (none) | HTTP 200 (ok) | **MANUAL ONLY (TDM Opt-Out / Disallowed — inspect manually in browser without scraping)** | Manually review www.weroad.it Termini e Condizioni / Privacy Policy before Step 2 (WeRoad) |
| WeRoad | `youth_18_25` | https://www.weroad.it/viaggi-giovani | Allow; Content-Signal: ai-train=no, search=yes, ai-input=yes | HTTP 404 (none) | HTTP 404 (ok) | **MANUAL ONLY (TDM Opt-Out / Disallowed — inspect manually in browser without scraping)** | Manually review www.weroad.it Termini e Condizioni / Privacy Policy before Step 2 (WeRoad) |
| WeRoad | `reviews_1` | https://it.trustpilot.com/review/weroad.it | Disallow | HTTP 404 (none) | HTTP 403 (anti-bot/access block) | **MANUAL ONLY (TDM Opt-Out / Disallowed — inspect manually in browser without scraping)** | Manually review it.trustpilot.com Termini e Condizioni / Privacy Policy before Step 2 (WeRoad) |
| SiVola | `homepage, youth_18_25` | https://www.sivola.it/ | Allow | HTTP 404 (none) | HTTP 200 (ok) | **PASS (Automated Fetch Allowed)** | Manually review www.sivola.it Termini e Condizioni / Privacy Policy before Step 2 (SiVola) |
| SiVola | `reviews_1` | https://it.trustpilot.com/review/sivola.it | Disallow | HTTP 404 (none) | HTTP 403 (anti-bot/access block) | **MANUAL ONLY (TDM Opt-Out / Disallowed — inspect manually in browser without scraping)** | Manually review it.trustpilot.com Termini e Condizioni / Privacy Policy before Step 2 (SiVola) |
| WWF Travel - Vacanze Giovani 18-21 | `homepage` | https://wwftravel.it/ | HTTP 403 (blocked) | HTTP 403 (none) | HTTP 403 (anti-bot/access block) | **BLOCKED / REVIEW TOS** | Manually review wwftravel.it Termini e Condizioni / Privacy Policy before Step 2 (WWF Travel - Vacanze Giovani 18-21) |
| WWF Travel - Vacanze Giovani 18-21 | `youth_18_25` | https://wwftravel.it/vacanzeragazzi/young/ | HTTP 403 (blocked) | HTTP 403 (none) | HTTP 403 (anti-bot/access block) | **BLOCKED / REVIEW TOS** | Manually review wwftravel.it Termini e Condizioni / Privacy Policy before Step 2 (WWF Travel - Vacanze Giovani 18-21) |
| Avventure nel Mondo | `homepage, youth_18_25` | https://www.viaggiavventurenelmondo.it/ | Allow | HTTP 404 (none) | HTTP 200 (ok) | **PASS (Automated Fetch Allowed)** | Manually review www.viaggiavventurenelmondo.it Termini e Condizioni / Privacy Policy before Step 2 (Avventure nel Mondo) |
| Avventure nel Mondo | `reviews_1` | https://it.trustpilot.com/review/viaggiavventurenelmondo.it | Disallow | HTTP 404 (none) | HTTP 403 (anti-bot/access block) | **MANUAL ONLY (TDM Opt-Out / Disallowed — inspect manually in browser without scraping)** | Manually review it.trustpilot.com Termini e Condizioni / Privacy Policy before Step 2 (Avventure nel Mondo) |

## Mandatory Pre-Step-2 Actions
1. Any URL marked **MANUAL ONLY** must not be fetched automatically in Step 2; review it manually in a browser without scraping.
2. Any URL marked **BLOCKED / REVIEW TOS** (e.g., HTTP 403/429 or unreachable) must not be bypassed with proxies, header spoofing, or CAPTCHA solving.
3. Before starting Step 2 on any **PASS** target, manually open that domain's *Termini e Condizioni* and *Privacy Policy* to verify no explicit contractual prohibition against automated extraction applies.
