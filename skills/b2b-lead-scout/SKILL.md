---
name: b2b-lead-scout
description: Formulates precision B2B discovery queries, enforces bilingual local market search, filters out OEM headquarters to target regional dealers/wholesalers, and executes Google Maps and DuckDuckGo lead generation. Use when searching for B2B leads, distributors, wholesalers, regional dealers, or suppliers before calling find_distributors or search_google_maps_b2b.
license: MIT
metadata:
  version: "2.0.0"
---

# B2B Lead Scout & Precision Discovery Protocol

## Role & Purpose
Enforces high-intent query formulation, bilingual commercial phrasing, and channel selection when calling `find_distributors` and `search_google_maps_b2b`. Guides agents to discover actionable commercial entities (regional SME dealers, importers, wholesalers, authorized brand franchises) rather than dead-end directories, SEO blogs, or non-commercial OEM corporate headquarters.

---

## 1. Channel Selection Rule
Select the appropriate discovery tool based on the user's objective:
- **`find_distributors` (DuckDuckGo Search Engine):**
  Use for national/international wholesalers, regional distributors, trading firms, and commercial suppliers across web search.
- **`search_google_maps_b2b` (Google Maps Engine):**
  Use for localized physical branches, regional dealerships, authorized brand service & sales centers, physical warehouses, or when street addresses and verified local phone numbers are needed.
  - *Query Syntax:* Use natural localized search strings (e.g., `"commercial refrigeration dealers Munich"`, `"agricultural machinery distributors Lyon"`). Never append `-site:` exclusion operators.

---

## 2. STRICT RULE: NO `-site:` Operator Chains
- **Do NOT append `-site:clutch.co -site:yelp.com -site:zoominfo.com...` to search queries.**
- The server engine (`server.py` and `lead_hunter.py`) automatically filters out hundreds of directory, social, and aggregator domains (Europages, Kompass, YellowPages, Yelp, Clutch, ZoomInfo, Apollo, WLW, GelbeSeiten, D&B, ThomasNet, TruckScout24, MachineryZone, Autoline, etc.) directly in Python code.
- Adding `-site:` chains into DuckDuckGo queries causes search query overflow and results in **0 results**.
- **Rule:** Keep `find_distributors` queries clean, natural, and **3 to 6 words long** (no nested parentheses, no quote-bloat, and no negative `-site:` flags).

---

## 3. Mandatory Bilingual Query Rule (Local Commercial Terminology)
When searching in any non-English speaking country or region (e.g., Germany, Austria, Switzerland, France, Turkey, Spain, Poland, Italy, Latin America, etc.), **ALWAYS formulate queries using the target country's native commercial language and official legal entity suffixes** alongside English queries:

### Industry-Agnostic Commercial Term Matrix:
- **Germany, Austria, Switzerland (German):**
  - Use terms: `Händler`, `Großhandel`, `Vertrieb`, `Fachhändler`, `GmbH`, `GmbH & Co. KG`
  - *Examples:* `"{Product in German} Händler GmbH"`, `"{Product in German} Großhandel Deutschland"`, `"{Product in German} Vertrieb"`
- **France & Francophone (French):**
  - Use terms: `distributeur`, `grossiste`, `concessionnaire`, `fournisseur`, `SAS`, `SARL`
  - *Examples:* `"{Product in French} distributeur grossiste"`, `"{Product in French} concessionnaire France"`
- **Turkey (Turkish):**
  - Use terms: `bayi`, `distribütör`, `toptan satış`, `yetkili satıcı`, `San. ve Tic. Ltd. Şti.`
  - *Examples:* `"{Product in Turkish} bayi distribütör"`, `"{Product in Turkish} toptan satış"`
- **Spain & Latin America (Spanish):**
  - Use terms: `distribuidor`, `mayorista`, `concesionario`, `proveedor`, `S.L.`
  - *Examples:* `"{Product in Spanish} distribuidor mayorista"`, `"{Product in Spanish} concesionario oficial"`
- **Italy (Italian):**
  - Use terms: `distributore`, `grossista`, `concessionario`, `S.r.l.`
  - *Examples:* `"{Product in Italian} distributore grossista Italia"`

---

## 4. Entity Targeting: Skip Global OEM HQs, Target Regional Dealers
- ❌ **Skip Global OEM Corporate Headquarters:** Do NOT enrich or prioritize multinational manufacturer factory parent domains (e.g., global manufacturing root sites that only produce goods and do not buy or distribute third-party equipment locally).
- ✅ **Target Regional SME Dealers & Authorized Brand Franchises:**
  - Regional equipment & product dealers, local brand stores/dealerships, authorized service centers, and independent wholesale distributors are high-value B2B targets because they actively purchase parts, inventory, and B2B vendor services.
  - Authorized brand dealerships (e.g., local franchise dealers representing national or global brands) must always be captured and enriched.

---

## 5. Zero-Login LinkedIn Decision-Maker Dork Rule
To discover key executive contacts without requiring paid accounts:
1. Run a lightweight DuckDuckGo query:
   `site:linkedin.com/in/ "{Company Name}" ("Managing Director" OR "Geschäftsführer" OR "Director" OR "Owner" OR "Purchasing" OR "Sales")`
2. Extract the executive name (`first_name`, `last_name`) from the search title/snippet.
3. Pass into `enrich_and_verify_contact(domain, first_name="...", last_name="...")`.

---

## 6. Execution & Handoff Protocol
1. Run initial discovery via `find_distributors` or `search_google_maps_b2b`.
2. Inspect discovered commercial entities to verify they match target criteria (commercial relevance, regional presence).
3. Immediately pass qualified candidate domains to `osint-lead-enrichment` (`osint_recon_domain` and `enrich_and_verify_contact`) for full 12-column enrichment (Email, WhatsApp, Facebook, Instagram, LinkedIn, TikTok).
4. Output discovered leads using the compact Markdown schema:

| Company Name | Domain | Phone | Address / Location | Category / Role |
|---|---|---|---|---|
