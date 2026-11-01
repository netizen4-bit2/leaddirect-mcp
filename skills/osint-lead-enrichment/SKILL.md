---
name: osint-lead-enrichment
description: Executes deep corporate OSINT enrichment, verifies business emails with zero bounces, uncovers WhatsApp and social profiles, and enforces full 12-column database population. Use when enriching leads discovered from find_distributors or search_google_maps_b2b.
license: MIT
metadata:
  version: "2.0.0"
---

# OSINT Lead Enrichment Protocol

## Role & Purpose
Orchestrates multi-layer corporate intelligence by chaining `osint_recon_domain` and `enrich_and_verify_contact` for leads gathered from `find_distributors` or `search_google_maps_b2b`. Automatically populates and synchronizes all 12 database columns (`Company Name`, `Domain`, `Email`, `Phone`, `WhatsApp`, `Facebook`, `Instagram`, `LinkedIn`, `TikTok`, `Address`, `Category`, `Date Added`) in both `LeadDirect_B2B_Leads.xlsx` and `leads_output.csv` on Desktop, while presenting clean, professional chat summaries.

---

## 1. Mandatory Full-Column Enrichment Rule
Whenever `find_distributors` or `search_google_maps_b2b` discovers candidate leads:
1. The agent **MUST run `osint_recon_domain` and/or `enrich_and_verify_contact` on each qualified regional dealer domain**.
2. Both tools automatically upsert and merge discovered contact points (`Email`, `Phone`, `WhatsApp`, `Facebook`, `Instagram`, `LinkedIn`, `TikTok`) directly into the matching row in `LeadDirect_B2B_Leads.xlsx` and `leads_output.csv`.
3. Never stop at basic discovery or leave contact channels un-scanned when enrichment tools can resolve direct emails, WhatsApp lines, and official social pages automatically.

---

## 2. Reconnaissance Waterfall (Strict Execution Order)

### Step 1: Execute `osint_recon_domain(domain)` First
Run passive OSINT reconnaissance on the root domain:
- **Subdomain Routing (`crt.sh`):** Inspect discovered SSL Certificate Transparency subdomains for B2B portals (`wholesale.domain.com`, `b2b.domain.com`, `dealers.domain.com`, `portal.domain.com`).
  - *Action Rule:* If an active B2B or dealer subdomain is returned, pass that URL as the `website_url` argument when calling `enrich_and_verify_contact` in Step 2.
- **Mail Provider Fingerprinting (DNS MX):** Use the detected MX provider to evaluate email permutation confidence:
  - **Google Workspace (`aspmx.l.google.com`):** High confidence in `{first}@{domain}` and `{first}.{last}@{domain}`.
  - **Microsoft 365 (`mail.protection.outlook.com`):** High confidence in `{first}.{last}@{domain}` and `{f}{last}@{domain}`.
  - **Zoho / Self-Hosted SMTP:** Elevated catch-all likelihood; prioritize scraped website addresses over guessed permutations.
- **Schema.org JSON-LD & Social Profiles:** Captures official corporate metadata (legal entity name, telephone, official email, and social media URLs).

### Step 2: Execute `enrich_and_verify_contact(domain, first_name, last_name, website_url)`
- **Executive Name Input:**
  - Pass `first_name` and `last_name` when found via public metadata or the LinkedIn Decision-Maker Dork (`site:linkedin.com/in/ "{Company Name}"`). If no executive name is known, omit `first_name` and `last_name` so the tool automatically scrapes `/contact`, `/kontakt`, `/impressum`, `/about`, and `/team` and decodes Cloudflare protected emails.
- **WhatsApp & Social Media Link Extraction:**
  - Extracts direct WhatsApp links (`wa.me/<number>`) and company profile URLs on LinkedIn, Instagram, Facebook, and TikTok.
- **Catch-All Bounce Defense (`catch_all_domain: true`):**
  - If `catch_all_domain: true`, discard unverified permutations and retain only verified scraped emails to protect sender reputation.

---

## 3. Token Hygiene & Required Output Schema
Never dump raw JSON blobs from `osint_recon_domain` or `enrich_and_verify_contact` into the chat history. Summarize enriched intelligence using the following exact Markdown table columns to ensure complete visibility into all 12 database columns without messy raw JSON dumps:

| Company Name | Domain | Email | Phone | WhatsApp | Social Media (FB/IG/LI/TT) | Category / Role |
|---|---|---|---|---|---|---|

### Guidelines for Table Columns:
- **WhatsApp:** Show verified WhatsApp link/number or `—` if unavailable.
- **Social Media (FB/IG/LI/TT):** Group available social URLs cleanly (e.g., `[LI](url) · [FB](url) · [IG](url)`) or `—` if none.
- **Category / Role:** Clearly note the company's regional business role (e.g., `Regional Equipment Dealer`, `Authorized Brand Store`, `Wholesale Distributor`).
