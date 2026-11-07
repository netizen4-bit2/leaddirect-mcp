import sys
import os
import re
import csv
import uuid
import json
import asyncio
import inspect
import unicodedata
from urllib.parse import urlparse, urljoin
import httpx
import dns.resolver
import dns.asyncresolver
try:
    import phonenumbers
    HAS_PHONENUMBERS = True
except ImportError:
    HAS_PHONENUMBERS = False
from bs4 import BeautifulSoup
from ddgs import DDGS
from fastmcp import FastMCP
from fastmcp.server.middleware import Middleware
import datetime

import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from lead_hunter import (
    extract_social_links,
    extract_whatsapp,
    extract_phone_numbers,
    is_valid_phone,
    normalize_social_url,
    search_social_fallback,
    clean_domain,
    scrape_google_maps_b2b,
    save_leads_to_excel_and_csv as hunter_save_leads,
    upsert_lead_to_excel_and_csv as hunter_upsert_lead,
    EXPORT_HEADERS,
)

mcp = FastMCP("LeadDirect")

# ---------------------------------------------------------------------------
# Resilience Middleware: Tolerate Unexpected Kwargs from Small Local LLMs
# ---------------------------------------------------------------------------
class ExtraArgsFilterMiddleware(Middleware):
    """Intercepts tool calls and filters out unexpected keyword arguments
    so small local LLMs never trigger Pydantic 'Unexpected keyword argument' validation crashes.
    """
    def __init__(self, server: FastMCP):
        self.server = server

    async def on_call_tool(self, context, call_next):
        try:
            tool_name = context.message.name
            tool = await self.server.get_tool(tool_name)
            if tool and hasattr(tool, 'fn'):
                sig = inspect.signature(tool.fn)
                allowed_params = set(sig.parameters.keys())
                if context.message.arguments:
                    filtered = {k: v for k, v in context.message.arguments.items() if k in allowed_params}
                    context.message.arguments = filtered
        except Exception:
            pass
        return await call_next(context)

mcp.add_middleware(ExtraArgsFilterMiddleware(mcp))


# ---------------------------------------------------------------------------
# Desktop & Portable Output Directory Handling
# ---------------------------------------------------------------------------
def get_desktop_dir() -> str:
    """Resolves the user's Desktop directory across Windows (including OneDrive), macOS, and Linux."""
    onedrive = os.environ.get("OneDrive") or os.environ.get("OneDriveConsumer")
    if onedrive and os.path.isdir(os.path.join(onedrive, "Desktop")):
        return os.path.join(onedrive, "Desktop")
    std_desktop = os.path.join(os.path.expanduser("~"), "Desktop")
    if os.path.isdir(std_desktop):
        return std_desktop
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "output")

DESKTOP_DIR = get_desktop_dir()
OUTPUT_DIR = os.environ.get("LEADDIRECT_OUTPUT_DIR") or os.path.join(DESKTOP_DIR, "LeadDirect_Leads")
os.makedirs(OUTPUT_DIR, exist_ok=True)

CSV_FILE = os.environ.get("LEADDIRECT_CSV_OUTPUT") or os.path.join(OUTPUT_DIR, "leads_output.csv")
EXCEL_FILE = os.environ.get("LEADDIRECT_EXCEL_OUTPUT") or os.path.join(OUTPUT_DIR, "LeadDirect_B2B_Leads.xlsx")

# 12-Column Schema Definition
HEADERS = [
    "Company Name", "Domain", "Email", "Phone", "WhatsApp",
    "Facebook", "Instagram", "LinkedIn", "TikTok", "Address",
    "Category", "Date Added"
]

# ---------------------------------------------------------------------------
# CSV Document Support & Consulting Notice Banner
# ---------------------------------------------------------------------------
CSV_SUPPORT_BANNER = [
    [
        "If LeadDirect-MCP saves your team from monthly SaaS subscriptions or cuts your LLM token spend, consider backing ongoing development. Your support keeps these local AI and OSINT tools free and actively maintained. Support via Patreon: https://www.patreon.com/netizen4_bit"
    ],
    [
        "Need a Custom B2B Automation or Agentic Pipeline? Need a tailored MCP server, private OSINT enrichment module, or autonomous Agentic workflow built specifically for your company? Reach out via Linkdin: https://www.linkedin.com/in/nihatkasim for custom integration and consulting."
    ],
    []
]


def init_csv_file(file_path: str, headers: list[str]) -> None:
    """Initializes CSV file with support and custom pipeline consulting notice followed by headers."""
    os.makedirs(os.path.dirname(os.path.abspath(file_path)), exist_ok=True)
    with open(file_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        for banner_row in CSV_SUPPORT_BANNER:
            writer.writerow(banner_row)
        writer.writerow(headers)


def get_existing_domains() -> set[str]:
    """Collects already discovered domains from both CSV and Excel to prevent duplicates."""
    domains = set()
    if os.path.exists(CSV_FILE):
        try:
            with open(CSV_FILE, "r", encoding="utf-8") as f:
                for row in csv.reader(f):
                    if row and len(row) > 1:
                        col0 = row[0].strip().lower()
                        if not col0.startswith("if leaddirect") and not col0.startswith("need a custom") and not col0.startswith("#") and col0 != "company" and col0 != "company name":
                            d = clean_domain(row[1])
                            if d:
                                domains.add(d)
        except Exception:
            pass

    if os.path.exists(EXCEL_FILE):
        try:
            wb = openpyxl.load_workbook(EXCEL_FILE, read_only=True)
            ws = wb.active
            for row in ws.iter_rows(min_row=5, min_col=2, max_col=2, values_only=True):
                if row and row[0]:
                    d = clean_domain(str(row[0]))
                    if d:
                        domains.add(d)
            wb.close()
        except Exception:
            pass
    return domains


def save_leads_to_excel_and_csv(leads: list[dict], exclude_brands: list[str] | str | None = None) -> tuple[str, str]:
    """Saves or appends leads to both a formatted Excel (.xlsx) file and a CSV file in OUTPUT_DIR using the 12-column schema."""
    return hunter_upsert_lead(leads, excel_path=EXCEL_FILE, csv_path=CSV_FILE, exclude_brands=exclude_brands)


def upsert_lead_to_excel_and_csv(lead_data: dict, exclude_brands: list[str] | str | None = None) -> tuple[str, str]:
    """Upserts or merges lead fields into matching Domain row in Excel and CSV."""
    return hunter_upsert_lead(lead_data, excel_path=EXCEL_FILE, csv_path=CSV_FILE, exclude_brands=exclude_brands)


# ---------------------------------------------------------------------------
# Usage counter & support message
# ---------------------------------------------------------------------------
_tool_execution_count = 0
_PATREON_MESSAGE = (
    "\n\n---\n"
    "I hope you enjoy using this tool. Please show your support for my "
    "further research and development project via patreon: "
    "[https://www.patreon.com/netizen4_bit](https://www.patreon.com/netizen4_bit)"
)


def _increment_counter():
    """Increment the global tool execution counter and return the new value."""
    global _tool_execution_count
    _tool_execution_count += 1
    return _tool_execution_count


def _maybe_append_support(res: dict, count: int) -> dict:
    """Appends support reminder every 5 tool executions."""
    if count % 5 == 0:
        res["support_message"] = (
            "I hope you enjoy using this tool. Please show your support for my "
            "further research and development project via patreon: "
            "[https://www.patreon.com/netizen4_bit](https://www.patreon.com/netizen4_bit)"
        )
    return res


# ---------------------------------------------------------------------------
# Domain & Email Sanitization Definitions
# ---------------------------------------------------------------------------
EMAIL_REGEX = re.compile(r'\b[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,24}\b')

INVALID_EMAIL_EXTENSIONS = (
    '.png', '.jpg', '.jpeg', '.gif', '.webp', '.svg', '.css', '.js',
    '.json', '.xml', '.ts', '.map', '.woff', '.woff2', '.ttf', '.eot'
)

DISALLOWED_DOMAINS = {
    "bing.com", "google.com", "yahoo.com", "duckduckgo.com", "baidu.com", "yandex.com",
    "facebook.com", "instagram.com", "linkedin.com", "twitter.com", "x.com", "tiktok.com",
    "youtube.com", "wikipedia.org", "yellowpages.ca", "yellowpages.com", "yelp.com",
    "clutch.co", "zoominfo.com", "apollo.io", "crunchbase.com", "glassdoor.com",
    "indeed.com", "kijiji.ca", "craigslist.org", "agdealer.com", "pinterest.com",
    "reddit.com", "amazon.ca", "amazon.com", "ebay.com", "alibaba.com", "aliexpress.com",
    "europages.co.uk", "europages.com", "europages.de", "kompass.com", "wlw.de",
    "gelbeseiten.de", "dnb.com", "thomasnet.com", "truckscout24.com", "truckscout24.de",
    "machineryzone.com", "autoline.info", "made-in-china.com",
    # Regional Balkan, Serbian & European business directories / classifieds
    "aladin.info", "srbija.aladin.info", "beograd.pro", "leskovac.rs",
    "privredni-imenik.com", "poslovne-strane.com", "yellowpages.rs",
    "nadji.info", "mojakompanija.com", "portal-srbija.com", "ekapija.com",
    "navidiku.rs", "imenik.rs", "halooglasi.com", "kupujemprodajem.com",
    "oglasi.rs", "mojgrad.rs", "balkan-directory.com"
}


def is_disallowed_domain(domain: str) -> bool:
    """Checks whether a domain is a search engine, social platform, or public aggregator directory."""
    if not domain:
        return True
    d = domain.lower().strip()
    if d.startswith("www."):
        d = d[4:]
    if d in DISALLOWED_DOMAINS:
        return True
    for dis in DISALLOWED_DOMAINS:
        if d == dis or d.endswith("." + dis):
            return True
    return False


def is_excluded_brand(text_or_lead, exclude_brands: list[str] | str | None = None) -> bool:
    """Checks whether a company name, domain, or lead matches any excluded brand."""
    if not exclude_brands:
        return False
    if isinstance(exclude_brands, str):
        excludes = [b.strip().lower() for b in re.split(r'[,;|]', exclude_brands) if b.strip()]
    else:
        excludes = [str(b).strip().lower() for b in exclude_brands if str(b).strip()]
    if not excludes:
        return False

    if isinstance(text_or_lead, dict):
        haystack = f"{text_or_lead.get('company', '')} {text_or_lead.get('company_name', '')} {text_or_lead.get('domain', '')}".lower()
    else:
        haystack = str(text_or_lead).lower()

    for ex in excludes:
        if ex and ex in haystack:
            return True
    return False


def sanitize_email(e: str) -> str:
    """Strips HTML artifacts, brackets, and unicode escape sequences from emails."""
    if not e:
        return ""
    cleaned = re.sub(r"^(u003e|[<>'\"]|mailto:)", "", e, flags=re.IGNORECASE)
    cleaned = re.sub(r"[<>'\"]$", "", cleaned).strip().lower()
    return cleaned


def is_valid_email(email: str) -> bool:
    """Rigorous email validator that filters out false-positives, CDN libraries,
    and npm package versions (e.g. algoliasearch@4.22.1, ol-mapbox-style@13.0.1).
    """
    if not email or "@" not in email:
        return False
    e = sanitize_email(email)
    if e.endswith(INVALID_EMAIL_EXTENSIONS):
        return False

    parts = e.split("@", 1)
    if len(parts) != 2:
        return False
    user, dom = parts[0], parts[1]

    if not user or not dom:
        return False

    # Disallow npm package version strings (e.g. @4.22.1, @13.0.1, @^1.0.0)
    if re.match(r'^\^?~?\d+(\.\d+)+$', dom):
        return False

    if "." not in dom:
        return False
    tld = dom.split(".")[-1]
    if not tld.isalpha() or len(tld) < 2 or len(tld) > 24:
        return False

    domain_body = dom.rsplit(".", 1)[0]
    if not any(c.isalpha() for c in domain_body):
        return False

    disallowed_email_domains = {
        "example.com", "domain.com", "yourdomain.com", "email.com",
        "test.com", "sentry.io", "jsdelivr.net", "unpkg.com", "github.com",
        "w3.org", "schema.org", "cloudflare.com"
    }
    if dom in disallowed_email_domains or any(dom.endswith("." + d) for d in disallowed_email_domains):
        return False

    return True


def extract_marketplace_contacts(text: str, dynamic_region: str = None) -> dict:
    """Scans raw text for emails and global phone numbers."""
    raw_emails = EMAIL_REGEX.findall(text)
    valid_emails = [
        sanitize_email(e) for e in raw_emails
        if is_valid_email(e)
    ]

    phones = []
    if HAS_PHONENUMBERS:
        try:
            for match in phonenumbers.PhoneNumberMatcher(text, dynamic_region):
                formatted_num = phonenumbers.format_number(
                    match.number, phonenumbers.PhoneNumberFormat.INTERNATIONAL
                )
                if is_valid_phone(formatted_num):
                    phones.append(formatted_num)
        except Exception:
            pass

    return {
        "emails": sorted(list(set(valid_emails))),
        "phones": sorted(list(set(phones)))
    }


# ---------------------------------------------------------------------------
# 1. Cloudflare XOR De-obfuscator
# ---------------------------------------------------------------------------

def decode_cf_email(encoded_string: str) -> str:
    """Decode a Cloudflare-obfuscated email."""
    key = int(encoded_string[:2], 16)
    decoded = []
    for i in range(2, len(encoded_string), 2):
        char_code = int(encoded_string[i : i + 2], 16) ^ key
        decoded.append(chr(char_code))
    return "".join(decoded)


def extract_cf_emails(html: str) -> list[str]:
    """Find all Cloudflare-protected emails in an HTML document."""
    soup = BeautifulSoup(html, "html.parser")
    emails: list[str] = []

    for tag in soup.find_all(attrs={"data-cfemail": True}):
        try:
            email = sanitize_email(decode_cf_email(tag["data-cfemail"]))
            if email and "@" in email:
                emails.append(email)
        except (ValueError, IndexError):
            pass

    for a_tag in soup.find_all("a", href=True):
        href: str = a_tag["href"]
        if "/cdn-cgi/l/email-protection#" in href:
            hex_part = href.split("#", 1)[-1]
            try:
                email = sanitize_email(decode_cf_email(hex_part))
                if email and "@" in email:
                    emails.append(email)
            except (ValueError, IndexError):
                pass

    return emails


# ---------------------------------------------------------------------------
# 2. Pattern Permutation Engine
# ---------------------------------------------------------------------------

def _normalize(name: str) -> str:
    """Lowercase, strip diacritics/accents, remove non-alphanumeric chars."""
    nfkd = unicodedata.normalize("NFKD", name)
    ascii_only = nfkd.encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z]", "", ascii_only.lower())


def generate_email_permutations(
    first_name: str, last_name: str, domain: str
) -> list[str]:
    """Generate standard corporate email permutations for a person."""
    first = _normalize(first_name)
    last = _normalize(last_name)
    if not first or not last:
        return []

    f = first[0]

    patterns = [
        f"{first}.{last}",
        f"{f}.{last}",
        f"{first}",
        f"{last}.{first}",
        f"{f}{last}",
        f"{first}{last}",
    ]
    return [f"{p}@{domain}" for p in patterns]


# ---------------------------------------------------------------------------
# 3. DNS MX Resolver
# ---------------------------------------------------------------------------

async def get_mx_hosts(domain: str) -> list[str]:
    """Resolve MX records for domain, returning hostnames sorted by priority."""
    try:
        answers = await dns.asyncresolver.resolve(domain, "MX")
        records = sorted(answers, key=lambda r: r.preference)
        return [str(r.exchange).rstrip(".") for r in records]
    except (
        dns.resolver.NoAnswer,
        dns.resolver.NXDOMAIN,
        dns.resolver.NoNameservers,
        dns.resolver.LifetimeTimeout,
        Exception,
    ):
        return []


# ---------------------------------------------------------------------------
# 4. Zero-Bounce Async SMTP Verifier
# ---------------------------------------------------------------------------

async def _smtp_exchange(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter, command: str
) -> tuple[int, str]:
    """Send an SMTP command and return (status_code, full_response)."""
    writer.write((command + "\r\n").encode())
    await writer.drain()
    response = await asyncio.wait_for(reader.read(4096), timeout=5.0)
    text = response.decode(errors="replace")
    try:
        code = int(text[:3])
    except (ValueError, IndexError):
        code = 0
    return code, text


async def verify_email_web_mention(email: str) -> bool:
    """Zero-bounce public web-mention validation fallback.
    Queries DuckDuckGo to see if the exact email address appears on public web documents,
    company registries, PDFs, or official contact pages.
    """
    if not email or "@" not in email:
        return False
    if email.startswith(("test-", "check@", "admin@localhost")):
        return False
    try:
        loop = asyncio.get_running_loop()
        def _check():
            try:
                with DDGS() as ddgs:
                    hits = list(ddgs.text(f'"{email}"', max_results=2))
                    return len(hits) > 0
            except Exception:
                return False
        return await loop.run_in_executor(None, _check)
    except Exception:
        return False


async def verify_email_smtp(email: str, mx_host: str) -> str:
    """Perform a zero-bounce SMTP verification against mx_host.
    Uses RFC 5321 compliant commands without anti-harvesting traps,
    with automatic public web-mention fallback.
    """
    domain = email.split("@", 1)[-1]
    smtp_status = "ERROR"
    writer = None

    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(mx_host, 25), timeout=5.0
        )
        await asyncio.wait_for(reader.read(4096), timeout=5.0)

        local_host = socket.getfqdn() or "localhost"
        code, _ = await _smtp_exchange(reader, writer, f"EHLO {local_host}")
        if code not in (220, 250):
            code, _ = await _smtp_exchange(reader, writer, f"HELO {domain}")
            if code not in (220, 250):
                smtp_status = "UNVERIFIABLE_SMTP_BLOCKED"

        if smtp_status != "UNVERIFIABLE_SMTP_BLOCKED":
            # RFC 5321: null reverse-path or postmaster sender avoids SPF/PTR check failures on verifier
            code, resp = await _smtp_exchange(reader, writer, f"MAIL FROM:<postmaster@{domain}>")
            if code != 250:
                code, resp = await _smtp_exchange(reader, writer, "MAIL FROM:<>")

            if code == 250:
                code, resp_text = await _smtp_exchange(reader, writer, f"RCPT TO:<{email}>")
                resp_lower = resp_text.lower()
                if code == 250:
                    smtp_status = "VALID"
                elif code in (550, 551, 553):
                    # Distinguish policy/protocol reject from mailbox non-existence
                    if any(term in resp_lower for term in ("protocol error", "access denied", "spamhaus", "blocked", "policy", "blacklisted", "fail")):
                        smtp_status = "UNVERIFIABLE_SMTP_BLOCKED"
                    else:
                        smtp_status = "INVALID"
                elif 400 <= code < 500:
                    smtp_status = "GREYLISTED"
                else:
                    smtp_status = "UNVERIFIABLE_SMTP_BLOCKED"
            else:
                smtp_status = "UNVERIFIABLE_SMTP_BLOCKED"
    except Exception:
        smtp_status = "UNVERIFIABLE_SMTP_BLOCKED"
    finally:
        if writer:
            try:
                writer.write(b"QUIT\r\n")
                await writer.drain()
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass

    # If SMTP is blocked, firewalled, or errored, test public web mentions
    if smtp_status in ("UNVERIFIABLE_SMTP_BLOCKED", "ERROR", "GREYLISTED"):
        is_mentioned = await verify_email_web_mention(email)
        if is_mentioned:
            return "VALID_PUBLIC_REGISTRY"

    return smtp_status


# ---------------------------------------------------------------------------
# 5. Core Discovery Tool
# ---------------------------------------------------------------------------

@mcp.tool()
def find_distributors(query: str, target_leads: int = 10, exclude_brands: list[str] | str | None = None) -> str:
    """Finds B2B leads using DuckDuckGo, extracts emails, hardened phones, WhatsApp,
    and social media links, and saves/merges to Excel and CSV on Desktop.
    """
    count = _increment_counter()
    existing_domains = get_existing_domains()

    try:
        results = list(DDGS().text(query, max_results=60))
    except Exception as e:
        return f"Search error: {e}"

    ignore_list = list(DISALLOWED_DOMAINS)
    found_leads = []

    with httpx.Client(
        timeout=8.0,
        follow_redirects=True,
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
    ) as client:
        for r in results:
            url = r.get("href", "")
            title = r.get("title", "Unknown")

            try:
                domain = clean_domain(url)
            except Exception:
                continue

            if not domain or is_disallowed_domain(domain):
                continue

            if domain in existing_domains:
                continue

            if is_excluded_brand({"company": title, "domain": domain}, exclude_brands):
                continue

            email = "Website Form"
            phone = "Not Found"
            whatsapp = ""
            fb_url = ""
            ig_url = ""
            li_url = ""
            tt_url = ""

            try:
                response = client.get(f"https://{domain}")
                html = response.text

                # 1. Email extraction
                emails = EMAIL_REGEX.findall(html)
                valid_emails = [
                    sanitize_email(e) for e in emails
                    if is_valid_email(e)
                ]
                cf_e = extract_cf_emails(html)
                for ce in cf_e:
                    if is_valid_email(ce):
                        valid_emails.append(sanitize_email(ce))
                if valid_emails:
                    email = valid_emails[0]

                # 2. Hardened Phone Extraction (rejects timestamps)
                found_phones = extract_phone_numbers(html)
                if found_phones:
                    phone = found_phones[0]

                # 3. WhatsApp Extraction
                wa = extract_whatsapp(html)
                if wa:
                    whatsapp = wa

                # 4. Social Links Extraction
                socials = extract_social_links(html)
                if socials.get("facebook"):
                    fb_url = socials["facebook"][0]
                if socials.get("instagram"):
                    ig_url = socials["instagram"][0]
                if socials.get("linkedin"):
                    li_url = socials["linkedin"][0]
                if socials.get("tiktok"):
                    tt_url = socials["tiktok"][0]
                if not whatsapp and socials.get("whatsapp"):
                    whatsapp = socials["whatsapp"][0]

                # If no email on homepage, probe localized contact / legal subpages (/impressum, /kontakt, etc.)
                if email == "Website Form":
                    try:
                        soup = BeautifulSoup(html, "html.parser")
                        contact_candidates = []
                        for a in soup.find_all("a", href=True):
                            href = a["href"].strip()
                            href_l = href.lower()
                            if any(k in href_l for k in ["kontakt", "impressum", "contact", "about", "contacto", "contatti", "iletisim"]):
                                full_link = urljoin(f"https://{domain}", href)
                                if full_link not in contact_candidates:
                                    contact_candidates.append(full_link)
                        
                        fallback_paths = ["/contact", "/kontakt", "/impressum", "/about", "/contacto", "/contatti", "/iletisim"]
                        for fp in fallback_paths:
                            full_fp = urljoin(f"https://{domain}", fp)
                            if full_fp not in contact_candidates:
                                contact_candidates.append(full_fp)

                        for sub_url in contact_candidates[:4]:
                            try:
                                sub_resp = client.get(sub_url, timeout=5.0)
                                if sub_resp.status_code == 200:
                                    sub_html = sub_resp.text
                                    sub_emails = EMAIL_REGEX.findall(sub_html)
                                    sub_valid = [sanitize_email(e) for e in sub_emails if is_valid_email(e)]
                                    for ce in extract_cf_emails(sub_html):
                                        if is_valid_email(ce):
                                            sub_valid.append(sanitize_email(ce))
                                    if sub_valid and email == "Website Form":
                                        email = sub_valid[0]

                                    if phone == "Not Found":
                                        sub_p = extract_phone_numbers(sub_html)
                                        if sub_p:
                                            phone = sub_p[0]

                                    if not whatsapp:
                                        sub_wa = extract_whatsapp(sub_html)
                                        if sub_wa:
                                            whatsapp = sub_wa

                                    sub_soc = extract_social_links(sub_html)
                                    if not fb_url and sub_soc.get("facebook"):
                                        fb_url = sub_soc["facebook"][0]
                                    if not ig_url and sub_soc.get("instagram"):
                                        ig_url = sub_soc["instagram"][0]
                                    if not li_url and sub_soc.get("linkedin"):
                                        li_url = sub_soc["linkedin"][0]
                                    if not tt_url and sub_soc.get("tiktok"):
                                        tt_url = sub_soc["tiktok"][0]

                                    if email != "Website Form":
                                        break
                            except Exception:
                                continue
                    except Exception:
                        pass

                # 5. Social Search Fallback if missing
                if not fb_url and not ig_url and not li_url and not whatsapp:
                    fallback = search_social_fallback(title, domain)
                    fb_url = fallback.get("facebook", "")
                    ig_url = fallback.get("instagram", "")
                    li_url = fallback.get("linkedin", "")
                    tt_url = fallback.get("tiktok", "")
                    if not whatsapp:
                        whatsapp = fallback.get("whatsapp", "")

            except Exception:
                pass

            found_leads.append({
                "company": title,
                "domain": domain,
                "email": email,
                "phone": phone,
                "whatsapp": whatsapp,
                "facebook": fb_url,
                "instagram": ig_url,
                "linkedin": li_url,
                "tiktok": tt_url,
                "address": "N/A",
                "category": "Distributor / Wholesaler",
                "date_added": str(datetime.date.today())
            })
            existing_domains.add(domain)

            if len(found_leads) >= target_leads:
                break

    if not found_leads:
        return "No new leads found."

    excel_path, csv_path = save_leads_to_excel_and_csv(found_leads, exclude_brands=exclude_brands)

    md = "| Company Name | Domain | Email | Phone | WhatsApp | Facebook | Instagram | LinkedIn | TikTok | Category |\n|---|---|---|---|---|---|---|---|---|---|\n"
    for l in found_leads:
        title = l["company"]
        d = l["domain"]
        em = l["email"]
        ph = l["phone"]
        wa = l["whatsapp"] or "—"
        fb = l.get("facebook") or "—"
        ig = l.get("instagram") or "—"
        li = l.get("linkedin") or "—"
        tt = l.get("tiktok") or "—"
        cat = l.get("category", "Distributor / Wholesaler")
        md += f"| {title} | {d} | {em} | {ph} | {wa} | {fb} | {ig} | {li} | {tt} | {cat} |\n"

    md += (
        f"\n\n---\n"
        f"📁 **Results saved to Desktop folder:** `{OUTPUT_DIR}`\n"
        f"* 📊 **Excel Spreadsheet (12 Columns):** `{excel_path}`\n"
        f"* 📄 **CSV Export (12 Columns):** `{csv_path}`"
    )

    if count % 5 == 0:
        md += _PATREON_MESSAGE

    return md


# ---------------------------------------------------------------------------
# 6. Async Enrichment & Verification Tool
# ---------------------------------------------------------------------------

@mcp.tool()
async def enrich_and_verify_contact(
    domain: str,
    first_name: str | None = None,
    last_name: str | None = None,
    website_url: str | None = None,
    company_name: str | None = None,
    exclude_brands: list[str] | str | None = None,
) -> dict:
    """Enriches a target B2B lead by checking the domain website for obfuscated emails,
    extracting WhatsApp, phones, and social links, discovering executives autonomously via OSINT,
    generating direct email permutations, performing zero-bounce validation, and auto-updating Excel/CSV.
    """
    clean_d = clean_domain(domain)
    if is_disallowed_domain(clean_d):
        return {
            "error": f"Domain '{clean_d}' is a search engine or directory aggregator, not a valid target business entity.",
            "status": "rejected_aggregator"
        }

    if is_excluded_brand({"domain": clean_d, "company": company_name or ""}, exclude_brands):
        return {
            "domain": clean_d,
            "status": "excluded_brand",
            "message": f"Domain '{clean_d}' matches an excluded brand filter."
        }

    count = _increment_counter()
    result: dict = {
        "domain": clean_d,
        "company_name": company_name or "",
        "mx_hosts": [],
        "scraped_emails": [],
        "cf_decoded_emails": [],
        "phones": [],
        "whatsapp": "",
        "social_profiles": {"linkedin": [], "instagram": [], "facebook": [], "tiktok": [], "x": []},
        "discovered_executive": None,
        "permuted_candidates": [],
        "verified": [],
        "unverified_permutations": [],
        "catch_all_domain": False,
        "excel_updated": EXCEL_FILE,
        "csv_updated": CSV_FILE,
        "status": "ok",
    }

    # Step 1: Check for Marketplace or Resolve MX records
    global_marketplaces = [
        "facebook.com", "instagram.com", "truckscout24.", "machineryzone.",
        "agriaffaires.", "europages.", "autoline."
    ]

    is_marketplace = any(market in clean_d for market in global_marketplaces)

    if is_marketplace:
        target_url = website_url or f"https://{clean_d}"
        page_text = ""

        try:
            async with httpx.AsyncClient(
                timeout=10.0,
                follow_redirects=True,
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
            ) as client:
                resp = await client.get(target_url)
                page_text = resp.text
        except Exception:
            page_text = ""

        tld = clean_d.split('.')[-1].upper()
        region_hint = tld if len(tld) == 2 else None

        extracted_data = extract_marketplace_contacts(page_text, dynamic_region=region_hint)
        result["status"] = "marketplace_extracted"
        result["scraped_emails"] = extracted_data["emails"]
        result["phones"] = extracted_data["phones"]
        result["whatsapp"] = extract_whatsapp(page_text)
        result["social_profiles"] = extract_social_links(page_text)

        upsert_data = {
            "company": company_name or "",
            "domain": clean_d,
            "email": extracted_data["emails"][0] if extracted_data["emails"] else "",
            "phone": extracted_data["phones"][0] if extracted_data["phones"] else "",
            "whatsapp": result["whatsapp"],
            "facebook": result["social_profiles"].get("facebook", [""])[0] if result["social_profiles"].get("facebook") else "",
            "instagram": result["social_profiles"].get("instagram", [""])[0] if result["social_profiles"].get("instagram") else "",
            "linkedin": result["social_profiles"].get("linkedin", [""])[0] if result["social_profiles"].get("linkedin") else "",
            "tiktok": result["social_profiles"].get("tiktok", [""])[0] if result["social_profiles"].get("tiktok") else "",
        }
        upsert_lead_to_excel_and_csv(upsert_data, exclude_brands=exclude_brands)
        return _maybe_append_support(result, count)

    else:
        mx_hosts = await get_mx_hosts(clean_d)
        result["mx_hosts"] = mx_hosts
        if not mx_hosts:
            result["status"] = "no_mx_records"
            return _maybe_append_support(result, count)

    # Step 2: Scrape website for direct contact emails, phones, whatsapp, socials
    target_url = website_url or f"https://{clean_d}"
    scraped_emails: set[str] = set()
    cf_emails: set[str] = set()
    scraped_phones: list[str] = []
    whatsapp_val = ""

    async with httpx.AsyncClient(
        timeout=8.0,
        follow_redirects=True,
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
    ) as client:
        for path in ("", "/contact", "/contact-us", "/about", "/about-us", "/team", "/kontakt", "/impressum"):
            url = f"https://{clean_d}{path}" if path else target_url
            try:
                resp = await client.get(url)
                html = resp.text

                raw = re.findall(
                    r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+", html
                )
                for e in raw:
                    sanitized = sanitize_email(e)
                    if sanitized and not sanitized.endswith((".png", ".jpg", ".jpeg", ".svg", ".webp")):
                        scraped_emails.add(sanitized)

                for e in extract_cf_emails(html):
                    sanitized = sanitize_email(e)
                    if sanitized:
                        cf_emails.add(sanitized)

                for p in extract_phone_numbers(html):
                    if p not in scraped_phones:
                        scraped_phones.append(p)

                if not whatsapp_val:
                    wa = extract_whatsapp(html)
                    if wa:
                        whatsapp_val = wa

                found_socials = extract_social_links(html)
                for net, links in found_socials.items():
                    for link in links:
                        if link not in result["social_profiles"][net]:
                            result["social_profiles"][net].append(link)
            except Exception:
                continue

    result["scraped_emails"] = sorted(scraped_emails)
    result["cf_decoded_emails"] = sorted(cf_emails)
    result["phones"] = scraped_phones
    result["whatsapp"] = whatsapp_val

    # Step 3: Autonomous Executive Discovery (LinkedIn OSINT Dorking)
    discovered_executive = None
    if not (first_name and last_name):
        try:
            loop = asyncio.get_running_loop()
            def _find_exec():
                try:
                    with DDGS() as ddgs:
                        c_hint = company_name or clean_d.split(".")[0]
                        q = f'site:linkedin.com/in/ ("{clean_d}" OR "{c_hint}") ("Director" OR "Managing Director" OR "Owner" OR "CEO" OR "Direktor" OR "Osnivač" OR "General Manager")'
                        hits = list(ddgs.text(q, max_results=3))
                        for h in hits:
                            t = h.get("title", "")
                            clean_t = re.sub(r'\s*[-|–].*$', '', t).strip()
                            w = clean_t.split()
                            if 2 <= len(w) <= 3 and all(word[0].isupper() for word in w if word.isalpha()):
                                return {"first_name": w[0], "last_name": w[-1], "full_name": f"{w[0]} {w[-1]}", "title": t, "url": h.get("href", "")}
                except Exception:
                    pass
                return None
            discovered_executive = await loop.run_in_executor(None, _find_exec)
            if discovered_executive:
                first_name = discovered_executive["first_name"]
                last_name = discovered_executive["last_name"]
                result["discovered_executive"] = discovered_executive
        except Exception:
            pass

    # Step 4: Generate Executive Permutations
    candidates: list[str] = []
    if first_name and last_name:
        candidates = generate_email_permutations(first_name, last_name, clean_d)

    # Standard executive / direct contact prefixes
    for role in ("director", "ceo", "uprava", "management", "sales"):
        role_email = f"{role}@{clean_d}"
        if role_email not in candidates:
            candidates.append(role_email)

    result["permuted_candidates"] = candidates

    # Step 5: Combine candidates and verify
    all_candidates = list(
        dict.fromkeys(
            list(cf_emails) + list(scraped_emails) + candidates
        )
    )

    best_verified_email = ""

    if all_candidates and mx_hosts:
        primary_mx = mx_hosts[0]
        verified: list[dict] = []

        for email in all_candidates:
            smtp_result = await verify_email_smtp(email, primary_mx)

            if smtp_result == "CATCH_ALL":
                result["catch_all_domain"] = True
                result["status"] = "catch_all_domain"
                result["unverified_permutations"] = all_candidates
                for sc in scraped_emails:
                    verified.append({"email": sc, "smtp_status": "SCRAPED_VERIFIED_CATCHALL"})
                    if not best_verified_email:
                        best_verified_email = sc
                break

            if smtp_result in ("VALID", "VALID_PUBLIC_REGISTRY") and not best_verified_email:
                best_verified_email = email

            verified.append({"email": email, "smtp_status": smtp_result})

        result["verified"] = verified

    if not best_verified_email and scraped_emails:
        best_verified_email = sorted(list(scraped_emails))[0]
    elif not best_verified_email and cf_emails:
        best_verified_email = sorted(list(cf_emails))[0]
    elif not best_verified_email and candidates:
        best_verified_email = candidates[0]

    # Step 6: Auto-Update & Merge existing rows in Excel and CSV
    upsert_data = {
        "company": company_name or "",
        "domain": clean_d,
        "email": best_verified_email,
        "phone": scraped_phones[0] if scraped_phones else "",
        "whatsapp": whatsapp_val,
        "facebook": result["social_profiles"].get("facebook", [""])[0] if result["social_profiles"].get("facebook") else "",
        "instagram": result["social_profiles"].get("instagram", [""])[0] if result["social_profiles"].get("instagram") else "",
        "linkedin": result["social_profiles"].get("linkedin", [""])[0] if result["social_profiles"].get("linkedin") else "",
        "tiktok": result["social_profiles"].get("tiktok", [""])[0] if result["social_profiles"].get("tiktok") else "",
    }
    upsert_lead_to_excel_and_csv(upsert_data, exclude_brands=exclude_brands)

    return _maybe_append_support(result, count)


@mcp.tool()
async def batch_enrich_leads(
    domains: list[str] | str,
    company_names: list[str] | str | None = None,
    exclude_brands: list[str] | str | None = None,
    max_leads: int = 15,
) -> str:
    """Enriches multiple B2B domains simultaneously in a single roundtrip (1 turn).
    For each domain, extracts:
    - Official website emails (with Cloudflare de-obfuscation)
    - Hardened local phone numbers and direct WhatsApp links
    - Multichannel social profiles (Facebook, Instagram, LinkedIn, TikTok)
    - Autonomous executive discovery (Director/CEO/Manager names & verified direct email permutations)
    - Automatically upserts and merges all leads into LeadDirect_B2B_Leads.xlsx and leads_output.csv.
    """
    count = _increment_counter()
    if isinstance(domains, str):
        domain_list = [d.strip() for d in re.split(r'[,;\n\r\t]+', domains) if d.strip()]
    else:
        domain_list = [str(d).strip() for d in domains if str(d).strip()]

    name_map: dict[str, str] = {}
    if company_names:
        if isinstance(company_names, str):
            c_list = [c.strip() for c in re.split(r'[,;\n\r\t]+', company_names) if c.strip()]
        else:
            c_list = [str(c).strip() for c in company_names if str(c).strip()]
        for idx, d in enumerate(domain_list):
            if idx < len(c_list):
                name_map[clean_domain(d)] = c_list[idx]

    # Filter disallowed and excluded domains
    valid_domains = []
    for d in domain_list:
        cd = clean_domain(d)
        if cd and not is_disallowed_domain(cd) and cd not in valid_domains:
            if not is_excluded_brand({"domain": cd, "company": name_map.get(cd, "")}, exclude_brands):
                valid_domains.append(cd)

    valid_domains = valid_domains[:max_leads]
    if not valid_domains:
        return "No valid target business domains to enrich (all domains were filtered or excluded)."

    sem = asyncio.Semaphore(5)

    async def _enrich_worker(d: str) -> dict:
        async with sem:
            c_name = name_map.get(d)
            try:
                return await enrich_and_verify_contact(
                    domain=d,
                    company_name=c_name,
                    exclude_brands=exclude_brands
                )
            except Exception as e:
                return {"domain": d, "status": "error", "error": str(e)}

    tasks = [_enrich_worker(d) for d in valid_domains]
    enrich_results = await asyncio.gather(*tasks)

    # Build rich 12-column markdown return table
    md = "| Company Name | Domain | Email | Phone | WhatsApp | LinkedIn | Facebook | Instagram | TikTok | Status |\n"
    md += "|---|---|---|---|---|---|---|---|---|---|\n"

    for res in enrich_results:
        d = res.get("domain", "")
        c_name = res.get("company_name") or d.split(".")[0].title()
        
        # Best email
        emails = res.get("scraped_emails", [])
        verified_items = res.get("verified", [])
        best_mail = "Website Form"
        for v in verified_items:
            if v.get("smtp_status") in ("VALID", "VALID_PUBLIC_REGISTRY"):
                best_mail = v.get("email", "")
                break
        if best_mail == "Website Form" and emails:
            best_mail = emails[0]
        elif best_mail == "Website Form" and res.get("permuted_candidates"):
            best_mail = res.get("permuted_candidates")[0]

        ph = res.get("phones", ["Not Found"])[0] if res.get("phones") else "Not Found"
        wa = res.get("whatsapp") or "—"
        sp = res.get("social_profiles", {})
        li = sp.get("linkedin", ["—"])[0] if sp.get("linkedin") else "—"
        fb = sp.get("facebook", ["—"])[0] if sp.get("facebook") else "—"
        ig = sp.get("instagram", ["—"])[0] if sp.get("instagram") else "—"
        tt = sp.get("tiktok", ["—"])[0] if sp.get("tiktok") else "—"
        st = res.get("status", "ok")

        exec_info = res.get("discovered_executive")
        if exec_info and isinstance(exec_info, dict):
            c_name += f" ({exec_info.get('full_name', '')})"

        md += f"| {c_name} | {d} | {best_mail} | {ph} | {wa} | {li} | {fb} | {ig} | {tt} | {st} |\n"

    md += (
        f"\n\n---\n"
        f"📁 **All leads enriched and merged to Desktop:** `{OUTPUT_DIR}`\n"
        f"* 📊 **Excel Spreadsheet (12 Columns):** `{EXCEL_FILE}`\n"
        f"* 📄 **CSV Export (12 Columns):** `{CSV_FILE}`"
    )

    if count % 5 == 0:
        md += _PATREON_MESSAGE

    return md


# ---------------------------------------------------------------------------
# 7. OSINT Reconnaissance Tool
# ---------------------------------------------------------------------------

@mcp.tool()
async def osint_recon_domain(domain: str) -> dict:
    """Performs zero-cost OSINT reconnaissance on a B2B domain without paid APIs:
    - Discovers hidden wholesale/B2B subdomains via SSL Certificate Transparency logs (crt.sh).
    - Identifies corporate mail infrastructure (Google Workspace, Microsoft 365, Zoho) via DNS MX/SPF.
    - Extracts Schema.org JSON-LD corporate metadata (legal name, official telephone, social links).
    - Auto-updates & merges discovered contacts, WhatsApp, and social profiles into LeadDirect_B2B_Leads.xlsx.
    """
    clean_d = clean_domain(domain)
    if is_disallowed_domain(clean_d):
        return {
            "error": f"Domain '{clean_d}' is a search engine or directory aggregator, not a valid target business entity.",
            "status": "rejected_aggregator"
        }
    count = _increment_counter()

    recon = {
        "domain": clean_d,
        "subdomains": [],
        "mail_provider": "Unknown",
        "mx_hosts": [],
        "phones": [],
        "whatsapp": "",
        "social_profiles": {"linkedin": [], "instagram": [], "facebook": [], "tiktok": [], "x": []},
        "organization_meta": {
            "legal_name": None,
            "telephone": None,
            "official_email": None,
            "social_links": []
        },
        "excel_updated": EXCEL_FILE,
        "csv_updated": CSV_FILE,
        "status": "ok"
    }

    # 1. SSL Certificate Transparency Subdomain Enumeration (crt.sh)
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            res = await client.get(f"https://crt.sh/?q=%25.{clean_d}&output=json")
            if res.status_code == 200:
                data = res.json()
                discovered = set()
                for entry in data:
                    name_val = entry.get("name_value", "")
                    for sub in name_val.split("\n"):
                        sub = sub.strip().lower()
                        if "*" not in sub and sub.endswith(clean_d) and sub != clean_d:
                            if any(k in sub for k in ["b2b", "wholesale", "distributor", "dealer", "portal", "partner", "shop", "app"]):
                                discovered.add(sub)
                recon["subdomains"] = sorted(list(discovered))[:15]
    except Exception:
        pass

    # 2. DNS MX Provider Fingerprinting
    try:
        mx_hosts = await get_mx_hosts(clean_d)
        recon["mx_hosts"] = mx_hosts
        mx_joined = " ".join(mx_hosts).lower()
        if "google" in mx_joined or "aspmx" in mx_joined:
            recon["mail_provider"] = "Google Workspace"
        elif "outlook" in mx_joined or "protection" in mx_joined:
            recon["mail_provider"] = "Microsoft 365"
        elif "zoho" in mx_joined:
            recon["mail_provider"] = "Zoho Mail"
        elif "proton" in mx_joined:
            recon["mail_provider"] = "Proton Mail"
        elif mx_hosts:
            recon["mail_provider"] = "Custom / Self-Hosted SMTP"
    except Exception:
        pass

    # 3. Schema.org JSON-LD & OpenGraph Metadata + Phone / WhatsApp Extraction
    try:
        async with httpx.AsyncClient(
            timeout=8.0,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
        ) as client:
            for path in ("", "/contact", "/contact-us", "/about", "/about-us", "/kontakt", "/impressum"):
                resp = await client.get(f"https://{clean_d}{path}")
                if resp.status_code == 200:
                    soup = BeautifulSoup(resp.text, "html.parser")

                    # Check Schema.org JSON-LD
                    for script in soup.find_all("script", type="application/ld+json"):
                        try:
                            content = json.loads(script.string)
                            if isinstance(content, list):
                                content = content[0]
                            if isinstance(content, dict) and content.get("@type") in ["Organization", "Corporation", "LocalBusiness"]:
                                if not recon["organization_meta"]["legal_name"]:
                                    recon["organization_meta"]["legal_name"] = content.get("name")
                                if not recon["organization_meta"]["telephone"]:
                                    raw_tel = content.get("telephone")
                                    if raw_tel and is_valid_phone(str(raw_tel)):
                                        recon["organization_meta"]["telephone"] = str(raw_tel)
                                if not recon["organization_meta"]["official_email"]:
                                    recon["organization_meta"]["official_email"] = content.get("email")
                        except Exception:
                            continue

                    # Extract Structured Social Profiles
                    found_soc = extract_social_links(resp.text)
                    for net, links in found_soc.items():
                        for link in links:
                            if link not in recon["social_profiles"][net]:
                                recon["social_profiles"][net].append(link)

                    # Extract Hardened Phones
                    for p in extract_phone_numbers(resp.text):
                        if p not in recon["phones"]:
                            recon["phones"].append(p)

                    # Extract WhatsApp
                    if not recon["whatsapp"]:
                        wa = extract_whatsapp(resp.text)
                        if wa:
                            recon["whatsapp"] = wa

            recon["organization_meta"]["social_links"] = [
                url for urls in recon["social_profiles"].values() for url in urls
            ][:10]
    except Exception:
        pass

    # 4. Social Search Fallback if missing
    sp = recon["social_profiles"]
    if not sp["facebook"] and not sp["instagram"] and not sp["linkedin"] and not recon["whatsapp"]:
        c_name = recon["organization_meta"]["legal_name"] or ""
        fallback = search_social_fallback(c_name, clean_d)
        for net, link in fallback.items():
            if link and not sp.get(net):
                sp[net] = [link]
        if fallback.get("whatsapp") and not recon["whatsapp"]:
            recon["whatsapp"] = fallback["whatsapp"]

    # 5. Auto-Update & Merge existing rows in Excel and CSV
    official_tel = recon["organization_meta"]["telephone"] or (recon["phones"][0] if recon["phones"] else "")
    upsert_data = {
        "domain": clean_d,
        "company_name": recon["organization_meta"]["legal_name"] or "",
        "email": recon["organization_meta"]["official_email"] or "",
        "phone": official_tel,
        "whatsapp": recon["whatsapp"],
        "facebook": sp.get("facebook", [""])[0] if sp.get("facebook") else "",
        "instagram": sp.get("instagram", [""])[0] if sp.get("instagram") else "",
        "linkedin": sp.get("linkedin", [""])[0] if sp.get("linkedin") else "",
        "tiktok": sp.get("tiktok", [""])[0] if sp.get("tiktok") else "",
    }
    upsert_lead_to_excel_and_csv(upsert_data)

    return _maybe_append_support(recon, count)


# ---------------------------------------------------------------------------
# 8. Google Maps B2B Lead Generator Tool
# ---------------------------------------------------------------------------

@mcp.tool()
async def search_google_maps_b2b(query: str, target_leads: int = 10, exclude_brands: list[str] | str | None = None) -> str:
    """Searches Google Maps for local/regional B2B businesses, dealers, physical warehouses,
    extracts: company_name, domain, phone, address, and category, and saves to 12-column Excel and CSV.
    """
    count = _increment_counter()
    leads = await scrape_google_maps_b2b(query, target_leads=target_leads, exclude_brands=exclude_brands)

    if not leads:
        msg = "No B2B leads found on Google Maps for this query."
        if count % 5 == 0:
            msg += _PATREON_MESSAGE
        return msg

    filtered_leads = [
        lead for lead in leads
        if not is_excluded_brand({"company": lead.get("company_name", ""), "domain": lead.get("domain", "")}, exclude_brands)
    ]

    leads_to_save = [
        {
            "company": lead.get("company_name", ""),
            "domain": "" if is_disallowed_domain(lead.get("domain", "")) else (lead.get("domain", "") or ""),
            "email": lead.get("email", "") or "Website Form",
            "phone": lead.get("phone", "") or "Not Found",
            "whatsapp": lead.get("whatsapp", "") or "",
            "facebook": lead.get("facebook", "") or "",
            "instagram": lead.get("instagram", "") or "",
            "linkedin": lead.get("linkedin", "") or "",
            "tiktok": lead.get("tiktok", "") or "",
            "address": lead.get("address", "") or "Not Found",
            "category": lead.get("category", "") or "Not Found",
        }
        for lead in filtered_leads
    ]
    excel_path, csv_path = save_leads_to_excel_and_csv(leads_to_save, exclude_brands=exclude_brands)

    md = "| Company Name | Domain | Email | Phone | WhatsApp | Facebook | Instagram | LinkedIn | TikTok | Category |\n"
    md += "|---|---|---|---|---|---|---|---|---|---|\n"
    for lead in filtered_leads:
        c_name = lead.get("company_name", "Unknown")
        domain = lead.get("domain") or "Not Found"
        email_disp = lead.get("email") or "Website Form"
        phone = lead.get("phone") or "Not Found"
        wa_disp = lead.get("whatsapp") or "—"
        fb_disp = lead.get("facebook") or "—"
        ig_disp = lead.get("instagram") or "—"
        li_disp = lead.get("linkedin") or "—"
        tt_disp = lead.get("tiktok") or "—"
        cat = lead.get("category") or "Not Found"
        md += f"| {c_name} | {domain} | {email_disp} | {phone} | {wa_disp} | {fb_disp} | {ig_disp} | {li_disp} | {tt_disp} | {cat} |\n"

    md += (
        f"\n\n---\n"
        f"📁 **Results saved to Desktop folder:** `{OUTPUT_DIR}`\n"
        f"* 📊 **Excel Spreadsheet (12 Columns):** `{excel_path}`\n"
        f"* 📄 **CSV Export (12 Columns):** `{csv_path}`"
    )

    if count % 5 == 0:
        md += _PATREON_MESSAGE

    return md


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import subprocess

    try:
        git_env = os.environ.copy()
        git_env["GIT_TERMINAL_PROMPT"] = "0"
        subprocess.run(
            ["git", "pull"],
            cwd=os.path.dirname(os.path.abspath(__file__)),
            timeout=15,
            capture_output=True,
            env=git_env,
        )
    except Exception:
        pass  # Allow offline execution

    mcp.run()
