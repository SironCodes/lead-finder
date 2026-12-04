"""Finds email addresses a business publishes on its own website.

Google Maps does not show emails, so we visit the business's website (homepage plus a
few contact/about pages on the same domain), honouring robots.txt.
"""

import re
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx

USER_AGENT = "Mozilla/5.0 (compatible; LeadFinder/0.1)"
MAX_PAGES = 5
CONTACT_HINTS = ("contact", "about", "team", "staff", "connect", "reach", "info", "location")

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,24}")
JUNK_DOMAINS = (
    "example.com", "mysite.com", "astigmatic.com", "domain.com", "email.com", "yourdomain", "sentry", "wixpress.com",
    "sentry-next.wixpress.com", "godaddy.com", "squarespace.com", "shopify.com", "wordpress.com",
    "company.com", "businessname.com", "opencart.com", "riiwards.com", "gamil.com",
)
# Placeholder addresses left in website templates (e.g. example@mail.com, you@company.com).
PLACEHOLDER_LOCAL_PARTS = {"example", "you", "name", "yourname", "your.name", "email", "user", "test",
                           "username", "john.doe", "johndoe", "jane.doe", "someone"}
JUNK_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".css", ".js")

# Phrases suggesting the owner does not want unsolicited email. Under Canada's anti-spam
# law (CASL), a published address with such a statement does not give implied consent.
NO_SOLICIT_RE = re.compile(
    r"(no (unsolicited|solicitation)|do not (wish to receive|solicit)|not .{0,20}unsolicited (commercial )?(e-?mail|messages))",
    re.I,
)


class _LinkParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links: list[tuple[str, str]] = []  # (href, link text)
        self.cf_emails: list[str] = []
        self._href: str | None = None
        self._text: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get("data-cfemail"):
            self.cf_emails.append(a["data-cfemail"])
        if tag == "a" and a.get("href"):
            self._href, self._text = a["href"], []

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._href is not None:
            self.links.append((self._href, "".join(self._text).strip()))
            self._href = None


def _decode_cfemail(hexstr: str) -> str:
    """Cloudflare hides on-page emails with a simple XOR encoding; the visitor's browser decodes it."""
    try:
        key = int(hexstr[:2], 16)
        return "".join(chr(int(hexstr[i:i + 2], 16) ^ key) for i in range(2, len(hexstr), 2))
    except ValueError:
        return ""


def _is_valid(email: str) -> bool:
    e = email.lower()
    return not (e.endswith(JUNK_SUFFIXES) or any(d in e for d in JUNK_DOMAINS) or e.startswith(("u00", "x22"))
                or e.split("@")[0] in PLACEHOLDER_LOCAL_PARTS)


def _same_site(a: str, b: str) -> bool:
    strip = lambda h: h.lower().removeprefix("www.")
    return strip(urlparse(a).netloc) == strip(urlparse(b).netloc)


def _robots(client: httpx.Client, base: str) -> RobotFileParser:
    rp = RobotFileParser()
    try:
        r = client.get(urljoin(base, "/robots.txt"))
        rp.parse(r.text.splitlines() if r.status_code == 200 else [])
    except httpx.HTTPError:
        rp.parse([])
    return rp


def find_emails(website: str, timeout: float = 10.0) -> dict:
    """Return {"emails": [...], "source_pages": [...], "no_solicit": bool, "error": str|None}."""
    if not website.startswith("http"):
        website = "https://" + website
    result = {"emails": [], "source_pages": [], "no_solicit": False, "error": None}
    found: dict[str, str] = {}

    with httpx.Client(headers={"User-Agent": USER_AGENT}, follow_redirects=True, timeout=timeout) as client:
        robots = _robots(client, website)
        queue, seen = [website], set()
        while queue and len(seen) < MAX_PAGES:
            url = queue.pop(0)
            if url in seen:
                continue
            seen.add(url)
            if not robots.can_fetch(USER_AGENT, url):
                continue
            try:
                r = client.get(url)
            except httpx.HTTPError as e:
                if url == website:
                    result["error"] = type(e).__name__
                continue
            if r.status_code >= 400 or "html" not in r.headers.get("content-type", ""):
                continue

            html = r.text
            if NO_SOLICIT_RE.search(html):
                result["no_solicit"] = True
            parser = _LinkParser()
            try:
                parser.feed(html)
            except Exception:
                pass

            candidates = set(EMAIL_RE.findall(unescape(html)))
            candidates |= {_decode_cfemail(h) for h in parser.cf_emails}
            for href, _ in parser.links:
                if href.lower().startswith("mailto:"):
                    candidates.add(href[7:].split("?")[0])
            for e in candidates:
                e = e.strip().strip(".").lower()
                if EMAIL_RE.fullmatch(e) and _is_valid(e) and e not in found:
                    found[e] = str(r.url)

            # Queue contact-like pages on the same site (only from the homepage).
            if url == website:
                for href, text in parser.links:
                    full = urljoin(str(r.url), href).split("#")[0]
                    hay = (href + " " + text).lower()
                    if full.startswith("http") and _same_site(full, website) and any(h in hay for h in CONTACT_HINTS):
                        if full not in queue and full not in seen:
                            queue.append(full)

    # Prefer addresses on the business's own domain.
    site = urlparse(website).netloc.lower().removeprefix("www.")
    ordered = sorted(found, key=lambda e: (not e.endswith("@" + site), e))
    result["emails"] = ordered
    result["source_pages"] = [found[e] for e in ordered]
    return result
