"""Collects business listings from Google Maps search results in the dedicated Chrome profile.

Google changes its page markup without notice. If extraction stops working, the CSS
selectors in SELECTORS below are the first place to look.
"""

import random
import re
import time
from dataclasses import dataclass
from urllib.parse import quote_plus, unquote, urlparse, parse_qs

from playwright.sync_api import BrowserContext, Page, TimeoutError as PWTimeout

SELECTORS = {
    "feed": 'div[role="feed"]',
    "result_link": 'a[href*="/maps/place/"]',
    "name": "h1",
    "category": 'button[jsaction*="category"]',
    "address": 'button[data-item-id="address"]',
    "website": 'a[data-item-id="authority"]',
    "phone": 'button[data-item-id^="phone:tel:"]',
    "rating_box": "div.F7nice",
}

PLACE_ID_RE = re.compile(r"!1s(0x[0-9a-f]+:0x[0-9a-f]+)")


class BlockedError(RuntimeError):
    """Raised when Google shows a CAPTCHA / unusual-traffic page that the user did not clear."""


@dataclass
class Listing:
    place_id: str
    maps_url: str
    name: str
    category: str | None = None
    address: str | None = None
    phone: str | None = None
    website: str | None = None
    rating: float | None = None
    review_count: int | None = None


def place_id_from_url(url: str) -> str:
    m = PLACE_ID_RE.search(url)
    return m.group(1) if m else url.split("?")[0]


def _pause(lo: float = 1.5, hi: float = 3.5) -> None:
    """Rate limit: wait a few seconds between page loads so we do not hammer Google."""
    time.sleep(random.uniform(lo, hi))


def _handle_consent(page: Page) -> None:
    """If Google shows a cookie-consent page, choose 'Reject all' (non-essential cookies off)."""
    if "consent.google" not in page.url:
        return
    for label in ("Reject all", "Tout refuser"):
        btn = page.get_by_role("button", name=label)
        if btn.count():
            btn.first.click()
            page.wait_for_load_state("domcontentloaded")
            return


def _check_blocked(page: Page, headless: bool) -> None:
    """Detect Google's 'unusual traffic' CAPTCHA page.

    This tool never tries to solve or bypass a CAPTCHA. In a visible window you can
    solve it yourself and press Enter; otherwise the run stops.
    """
    if "/sorry/" not in page.url and not page.locator("form#captcha-form").count():
        return
    if headless:
        raise BlockedError("Google showed a CAPTCHA. Stop for a while, then retry without --headless.")
    input("\nGoogle is showing a CAPTCHA in the Chrome window. Solve it there yourself, "
          "then press Enter here to continue (Ctrl+C to quit)... ")
    if "/sorry/" in page.url:
        raise BlockedError("Still blocked by Google. Wait a few hours before running again.")


def _text(page: Page, selector: str) -> str | None:
    loc = page.locator(selector).first
    try:
        return loc.inner_text(timeout=1500).strip() or None
    except PWTimeout:
        return None


def _attr(page: Page, selector: str, name: str) -> str | None:
    loc = page.locator(selector).first
    try:
        return loc.get_attribute(name, timeout=1500)
    except PWTimeout:
        return None


def _clean_website(href: str | None) -> str | None:
    if not href:
        return None
    # Some links are Google redirects: https://www.google.com/url?q=https://example.com/...
    if "google." in urlparse(href).netloc and "/url" in href:
        q = parse_qs(urlparse(href).query).get("q")
        href = q[0] if q else None
    return unquote(href) if href else None


def collect_result_urls(page: Page, query: str, limit: int, headless: bool) -> list[str]:
    """Search Maps and scroll the results panel until `limit` place URLs are found."""
    page.goto(f"https://www.google.com/maps/search/{quote_plus(query)}?hl=en", wait_until="domcontentloaded")
    _handle_consent(page)
    _check_blocked(page, headless)

    try:
        page.wait_for_selector(SELECTORS["feed"], timeout=15000)
    except PWTimeout:
        # A very specific query can open a single place directly instead of a list.
        if "/maps/place/" in page.url:
            return [page.url]
        _check_blocked(page, headless)
        return []

    feed = page.locator(SELECTORS["feed"])
    urls: list[str] = []
    stale_rounds = 0
    while len(urls) < limit and stale_rounds < 4:
        hrefs = feed.locator(SELECTORS["result_link"]).evaluate_all("els => els.map(e => e.href)")
        before = len(urls)
        for h in hrefs:
            if h not in urls:
                urls.append(h)
        if "reached the end of the list" in (feed.inner_text() or ""):
            break
        stale_rounds = stale_rounds + 1 if len(urls) == before else 0
        feed.evaluate("el => el.scrollBy(0, el.scrollHeight)")
        _pause(1.2, 2.5)
        _check_blocked(page, headless)
    return urls[:limit]


def scrape_place(page: Page, url: str, headless: bool) -> Listing | None:
    page.goto(url if "hl=" in url else url + ("&" if "?" in url else "?") + "hl=en",
              wait_until="domcontentloaded")
    _check_blocked(page, headless)
    try:
        page.wait_for_selector(SELECTORS["name"], timeout=10000)
    except PWTimeout:
        return None

    name = _text(page, SELECTORS["name"])
    if not name:
        return None

    address = _attr(page, SELECTORS["address"], "aria-label")
    if address:
        address = address.removeprefix("Address:").strip()

    phone = _attr(page, SELECTORS["phone"], "data-item-id")
    if phone:
        phone = phone.removeprefix("phone:tel:")

    rating = review_count = None
    box = _text(page, SELECTORS["rating_box"])
    if box:
        m = re.search(r"(\d[.,]\d)", box)
        rating = float(m.group(1).replace(",", ".")) if m else None
        m = re.search(r"\(([\d,\s]+)\)", box)
        review_count = int(re.sub(r"\D", "", m.group(1))) if m else None

    return Listing(
        place_id=place_id_from_url(page.url) if PLACE_ID_RE.search(page.url) else place_id_from_url(url),
        maps_url=url.split("?")[0],
        name=name,
        category=_text(page, SELECTORS["category"]),
        address=address,
        phone=phone,
        website=_clean_website(_attr(page, SELECTORS["website"], "href")),
        rating=rating,
        review_count=review_count,
    )


def search(context: BrowserContext, query: str, limit: int, headless: bool,
           skip_place_ids: set[str] | None = None):
    """Yield Listing objects for a Maps search. Already-known places are skipped."""
    skip_place_ids = skip_place_ids or set()
    page = context.pages[0] if context.pages else context.new_page()
    urls = collect_result_urls(page, query, limit, headless)
    print(f"Found {len(urls)} result(s) for '{query}'.")
    for i, url in enumerate(urls, 1):
        if place_id_from_url(url) in skip_place_ids:
            print(f"  [{i}/{len(urls)}] already in database, skipping")
            continue
        _pause()
        listing = scrape_place(page, url, headless)
        if listing:
            print(f"  [{i}/{len(urls)}] {listing.name}")
            yield listing
