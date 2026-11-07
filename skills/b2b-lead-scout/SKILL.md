---
name: b2b-lead-scout
description: Formulates precision B2B discovery queries, enforces bilingual local market search, filters out OEM headquarters to target regional dealers/wholesalers, and executes Google Maps and DuckDuckGo lead generation. Use when searching for B2B leads, distributors, wholesalers, regional dealers, or suppliers before calling find_distributors or search_google_maps_b2b.
license: MIT
metadata:
  version: "2.1.0"
---

# B2B Lead Scout & Precision Discovery Protocol

## Role & Purpose
Enforces high-intent query formulation, bilingual commercial phrasing, brand exclusion, and channel selection when calling `find_distributors` and `search_google_maps_b2b`. Guides agents to discover actionable commercial entities (regional SME dealers, importers, wholesalers, authorized brand franchises) rather than dead-end directories, SEO blogs, or non-commercial OEM corporate headquarters.

---

## 1. Channel Selection Rule
Select the appropriate discovery tool based on the user's objective:
- **`find_distributors(query, target_leads=10, exclude_brands=None)` (DuckDuckGo Search Engine):**
  Use for national/international wholesalers, regional distributors, trading firms, and commercial suppliers across web search.
- **`search_google_maps_b2b(query, target_leads=10, exclude_brands=None)` (Google Maps Engine):**
  Use for localized physical branches, regional dealerships, authorized brand service & sales centers, physical warehouses, or when street addresses and verified local phone numbers are needed.
  - *Query Syntax:* Use natural localized search strings (e.g., `"commercial refrigeration dealers Munich"`, `"agricultural machinery distributors Lyon"`). Never append `-site:` exclusion operators.

---

## 2. STRICT RULE: NO `-site:` Operator Chains
- **Do NOT append `-site:clutch.co -site:yelp.com -site:zoominfo.com...` to search queries.**
- The server engine (`server.py` and `lead_hunter.py`) automatically filters out hundreds of directory, social, and aggregator domains (Europages, Kompass, YellowPages, Yelp, Clutch, ZoomInfo, Apollo, WLW, GelbeSeiten, D&B, ThomasNet, TruckScout24, MachineryZone, Autoline, Aladin, Beograd.pro, Leskovac.rs, Privredni-Imenik, etc.) directly in Python code.
- Adding `-site:` chains into DuckDuckGo queries causes search query overflow and results in **0 results**.
- **Rule:** Keep `find_distributors` queries clean, natural, and **3 to 6 words long** (no nested parentheses, no quote-bloat, and no negative `-site:` flags).

---

## 3. Mandatory Bilingual Query Rule (Local Commercial Terminology)
When searching in any non-English speaking country or region (e.g., Germany, Austria, Switzerland, France, Turkey, Spain, Poland, Italy, Serbia/Balkans, etc.), **ALWAYS formulate queries using the target country's native commercial language and official legal entity suffixes** alongside English queries:

### Industry-Agnostic Commercial Term Matrix:
- **Germany, Austria, Switzerland (German):**
  - Use terms: `Händler`, `Großhandel`, `Vertrieb`, `Fachhändler`, `GmbH`, `GmbH & Co. KG`
  - *Examples:* `"{Product in German} Händler GmbH"`, `"{Product in German} Großhandel Deutschland"`, `"{Product in German} Vertrieb"`
- **France & Francophone (French):**
  - Use terms: `distributeur`, `grossiste`, `concessionnaire`, `fournisseur`, `SAS`, `SARL`
  - *Examples:* `"{Product in French} distributeur grossiste"`, `"{Product in French} concessionnaire France"`
- **Serbia, Croatia, Bosnia (Serbian / Bosnian / Croatian):**
  - Use terms: `distributer`, `veleprodaja`, `prodaja`, `montaža`, `servis`, `DOO`, `d.o.o.`
  - Cyrillic: `дистрибутер`, `велепродаја`, `монтажа`, `сервис`, `Д.О.О.`
  - *Examples:* `"{Product} prodaja i montaza DOO"`, `"{Product in Cyrillic} сервисери компанија"`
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

## 4. Entity Targeting: Skip Global OEM HQs via `exclude_brands`
- ❌ **Skip Global OEM Corporate Headquarters:** Whenever a user requests omitting global multinational brands (e.g. Schindler, Kone, Otis, ThyssenKrupp, Orona, Sigma), pass them directly into `exclude_brands`:
  ```python
  find_distributors(query="elevator company Serbia DOO", exclude_brands=["Schindler", "Kone", "Otis", "ThyssenKrupp", "Orona", "Sigma"])
  ```
- ✅ **Target Regional SME Dealers & Authorized Brand Franchises:**
  - Regional equipment & product dealers, local brand stores/dealerships, authorized service centers, and independent wholesale distributors are high-value B2B targets because they actively purchase parts, inventory, and B2B vendor services.

---

## 5. Execution & Handoff Protocol
1. Run initial discovery via `find_distributors` or `search_google_maps_b2b` (passing `exclude_brands` if specified).
2. Immediately hand off discovered commercial domains in bulk to `batch_enrich_leads(domains=[...], exclude_brands=[...])` in `osint-lead-enrichment`.
3. Present qualified leads with all 12 database columns populated.
