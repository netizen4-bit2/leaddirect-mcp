---
name: osint-lead-enrichment
description: Executes deep corporate OSINT enrichment, verifies business emails with zero bounces, uncovers WhatsApp and social profiles, and enforces full 12-column database population. Use when enriching leads discovered from find_distributors or search_google_maps_b2b.
license: MIT
metadata:
  version: "2.1.0"
---

# OSINT Lead Enrichment Protocol

## Role & Purpose
Orchestrates multi-layer corporate intelligence by chaining `batch_enrich_leads`, `enrich_and_verify_contact`, and `osint_recon_domain`. Automatically populates and synchronizes all 12 database columns (`Company Name`, `Domain`, `Email`, `Phone`, `WhatsApp`, `Facebook`, `Instagram`, `LinkedIn`, `TikTok`, `Address`, `Category`, `Date Added`) in both `LeadDirect_B2B_Leads.xlsx` and `leads_output.csv` on Desktop.

---

## 1. High-Speed 1-Turn Batch Enrichment (`batch_enrich_leads`)
For multiple candidate leads, **ALWAYS prefer calling `batch_enrich_leads`** instead of running 10–15 individual tool turns:
```python
batch_enrich_leads(
    domains=["dessmanlift.rs", "elevator.rs", "zetaliftovi.rs", "gtlift.co.rs"],
    company_names=["Dessman Lift", "Elevator DOO", "Zeta Liftovi", "GT Lift"],
    exclude_brands=["Schindler", "Kone", "Otis"]
)
```
- **Concurrency & Speed:** Enriches multiple domains concurrently in Python in ~3 seconds.
- **Autonomous Executive Discovery:** If no names are provided, automatically scrapes public LinkedIn dorks for Company Directors / CEOs / Managing Directors (`Direktor`, `Osnivač`, `General Manager`), generates direct email permutations (`first.last@domain`, `first@domain`), and tests them.
- **Zero-Bounce Email Verification:** Uses RFC 5321 compliant SMTP probes with automatic DuckDuckGo public registry/mention fallback validation.
- **Database Synchronization:** Automatically updates and merges all 12 columns into `LeadDirect_B2B_Leads.xlsx` and `leads_output.csv` on Desktop in a single turn.

---

## 2. Granular Single-Lead Reconnaissance Waterfall

### Step 1: Execute `osint_recon_domain(domain)`
Run passive OSINT reconnaissance on individual root domains:
- **Subdomain Routing (`crt.sh`):** Inspect discovered SSL Certificate Transparency subdomains for B2B portals (`wholesale.domain.com`, `b2b.domain.com`, `dealers.domain.com`).
- **Mail Provider Fingerprinting (DNS MX):** Identifies mail clusters (Google Workspace, Microsoft 365, Loopia, cPanel).

### Step 2: Execute `enrich_and_verify_contact(domain, first_name, last_name, company_name, exclude_brands)`
- **Autonomous Decision-Maker Discovery:** If `first_name` and `last_name` are not provided, the tool automatically executes an OSINT LinkedIn dork to find the managing director, owner, or CEO, generates direct email permutations, and validates them.
- **WhatsApp & Social Media Extraction:** Captures direct WhatsApp links (`wa.me/<number>`) and company profile URLs on LinkedIn, Instagram, Facebook, and TikTok.
- **Public Web-Mention Validation:** If SMTP Port 25 is firewalled, verifies email existence against public commercial registries and web filings.

---

## 3. Token Hygiene & Required Output Schema
Never dump raw JSON blobs into the chat history. Output enriched intelligence using the following exact Markdown table:

| Company Name | Domain | Email | Phone | WhatsApp | LinkedIn | Facebook | Instagram | TikTok | Status |
|---|---|---|---|---|---|---|---|---|---|

### Guidelines for Table Columns:
- **Email:** Show verified direct executive email or official scraped contact address.
- **WhatsApp:** Show verified WhatsApp link/number or `—` if unavailable.
- **Social Media:** Show official URLs or `—` if none.
- **Status:** `VALID`, `VALID_PUBLIC_REGISTRY`, `SCRAPED_VERIFIED_CATCHALL`, or `ok`.
