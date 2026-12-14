# Competitive Intelligence Research Scope (Step 1)

## 1. Venture & Dual-Buyer Context

- **Concept:** Post-high school graduation (*post-maturità*) rite-of-passage group trips for curious **18–21-year-olds** in Italy. Core differentiators: **zero alcohol**, **minimal/managed phone use**, **hands-on field work**, **direct local contact**, and **practical real-world challenges** pushing participants out of their comfort zone before university or work.
- **Dual-Sided Buyer Dynamic:**
  - **End Users (18–21):** Bright, curious high school graduates seeking authentic adventure, personal capability, and real camaraderie over standard party holidays (e.g., Pag, Corfu) or superficial tourist traps.
  - **Economic Buyers (Parents):** Entrepreneurial and professional Italian parents willing to fund a formative, structured, safe experience rather than a standard beach vacation.
- **Operational Backing:** Technical and legal tour operator framework (contracts, ticketing, insurance) provided by Italian partner agency **Picus Travel**, paired with initial local on-the-ground contacts in **Morocco**, **Kenya**, and **New York**.

---

## 2. Competitor Landscape & Tiers (Italy)

| Tier | Competitor | Primary Domain | Strategic Relevance to Niche |
| :--- | :--- | :--- | :--- |
| **Tier 1: Direct / Adjacent Youth & Maturità** | **FUN! / WeHaveFun** | `https://wehavefun.it` | Classic *Viaggi di Maturità* and youth event/adventure tours; direct benchmark for post-high-school seasonality, pricing, and party-first messaging. |
| **Tier 1: Direct / Adjacent Youth & Maturità** | **Utravel** | `https://www.utravel.it` | Gen-Z / university-adjacent club & group adventure travel; strong benchmark for youth affordability, WhatsApp/community onboarding, and parent-acceptable framing. |
| **Tier 1: Direct / Adjacent Youth & Maturità** | **Vibemakers** *(provisional match for "Vibesmake")* | `https://vibemakers.travel` | Youth social/vibe group travel (*viaggi di gruppo tra sconosciuti*) focused on breaking comfort zones and peer bonding. |
| **Tier 2: Social / Adventure Group Travel** | **WeRoad** | `https://www.weroad.it` | Dominant Italian social group operator with explicit **18–25** cohort segmentation (`/viaggi-giovani`); sets expectations for *cassa comune*, coordinator model, and social proof. |
| **Tier 2: Social / Adventure Group Travel** | **SiVola** | `https://www.sivola.it` | Creator-led group adventure travel in Italy; key benchmark for creator/ambassador trust, reportage-style storytelling, and high-margin positioning. |
| **Tier 3: Formative / Nature / Volunteer Alternatives** | **WWF Travel — Vacanze Giovani 18–21** | `https://wwftravel.it/vacanzeragazzi/young/` | Closest parent-trusted **18–21** structured nature/field-immersion benchmark (citizen science, sailing research, outdoor camps without party focus). |
| **Tier 3: Formative / Nature / Volunteer Alternatives** | **Avventure nel Mondo** | `https://www.viaggiavventurenelmondo.it` | Pioneer of raw, essential expedition travel and *Viaggi Volunteer* programs; benchmark for low-comfort logistics, *cassa comune* transparency, and volunteer fatigue vs. authentic grit. |

---

## 3. Five Dual-Buyer Decision Questions

1. **Pricing & Inclusions:**
   What are the base prices, trip durations, and excluded costs (flights, *cassa comune* / local kitty, mandatory insurance, activity add-ons) across tiers—and how do competitors justify price-to-value differently to 18–21 travelers vs. paying parents?
2. **Top Customer Pain Points & Churn Triggers:**
   What do 18–25 travelers (and parents in reviews/forums) complain about most—e.g., rushed "checklist" itineraries, alcohol/party peer pressure, superficial tourist traps, inconsistent coordinator quality, hidden *cassa comune* overruns, or poor pre-departure communication?
3. **Safety, Structure & Parent Trust Signals:**
   How do competitors reassure parents (or fail to) regarding legal tour operator licensing, vetted local partners, 24/7 emergency protocols, supervision/accountability for 18–21s, and group culture rules?
4. **Unmet "Growth / Discomfort" Gap:**
   Where do existing Italian offerings feel over-curated (Instagrammable hotel hopping), too party-centric, or too much like unpaid NGO labor/voluntourism rather than a structured personal rite of passage applicable to destinations like **Morocco**, **Kenya**, and **New York**?
5. **Messaging & Acquisition Channels:**
   How do operators split messaging and acquisition between 18–21s and parents—e.g., TikTok/Instagram Reels, creator coordinators, university/high-school ambassadors, parent info packs, FAQ transparency, and referral loops?

---

## 4. Pre-Crawl `robots.txt` & Terms-of-Service Audit Checklist

Run `python scripts/check_robots.py` (or `uv run python scripts/check_robots.py`) to populate technical crawlability columns before any automated collection. **Any competitor showing a TDM reservation (`§ 44b UrhG`) or restrictive `Disallow` rule must be reviewed manually via browser desk research rather than automated scraping.**

| Competitor | Domain | `robots.txt` Status | TDM Opt-Out (`tdmrep.json` / Headers / `robots.txt`) | ToS Anti-Scraping / AI Clause Review | Approved Public URLs for Step 2 | Audit Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **FUN! / WeHaveFun** | `wehavefun.it` | Pending script run | Pending script run | Pending manual ToS review | Homepage, youth/maturità pages, FAQ/ToS | `PENDING` |
| **Utravel** | `utravel.it` | Pending script run | Pending script run | Pending manual ToS review | Homepage, youth/club pages, FAQ/privacy/ToS | `PENDING` |
| **Vibemakers** | `vibemakers.travel` | Pending script run | Pending script run | Pending manual ToS review | Homepage, trip calendar, FAQ/privacy/terms | `PENDING` |
| **WeRoad** | `weroad.it` | Pending script run | Pending script run | Pending manual ToS review | Homepage, `/viaggi-giovani`, FAQ/ToS | `PENDING` |
| **SiVola** | `sivola.it` | Pending script run | Pending script run | Pending manual ToS review | Homepage, group trips, FAQ/ToS | `PENDING` |
| **WWF Travel (18–21)** | `wwftravel.it` | Pending script run | Pending script run | Pending manual ToS review | `/vacanzeragazzi/young/`, FAQ/ToS | `PENDING` |
| **Avventure nel Mondo** | `viaggiavventurenelmondo.it` | Pending script run | Pending script run | Pending manual ToS review | Homepage, volunteer/youth pages, FAQ/ToS | `PENDING` |
