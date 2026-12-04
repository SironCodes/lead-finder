"""Heuristics for deciding whether a business is independent or part of a chain/franchise.

No public data source labels "independent" reliably, so this is a best guess. Rules:
  1. Name matches a known chain/franchise brand (edit KNOWN_CHAINS to suit your area).
  2. Its website looks like a store-locator page (e.g. /locations/waterloo).
  3. The same website domain appears on 3+ different listings in your database
     (social media / site-builder domains are ignored).
Review results before outreach; false positives and negatives will happen.
"""

import re
from urllib.parse import urlparse

KNOWN_CHAINS = {
    # Food and coffee
    "tim hortons", "mcdonald's", "starbucks", "subway", "a&w", "wendy's", "burger king",
    "pizza pizza", "domino's", "pizza hut", "little caesars", "kfc", "popeyes", "harvey's",
    "mary brown's", "dairy queen", "taco bell", "chipotle", "five guys", "freshii", "booster juice",
    "second cup", "country style", "boston pizza", "the keg", "east side mario's", "kelsey's",
    "montana's", "swiss chalet", "st-hubert", "jack astor's", "milestones", "earls", "cactus club",
    "osmow's", "mr. sub", "quesada", "barburrito", "mucho burrito", "chatime", "coco fresh tea",
    "papa john's", "241 pizza", "panago", "dominos",
    # Retail and services
    "shoppers drug mart", "rexall", "loblaws", "no frills", "sobeys", "food basics",
    "walmart", "costco", "canadian tire", "home depot", "rona", "lowe's", "best buy", "staples",
    "dollarama", "winners", "marshalls", "petsmart", "pet valu", "sport chek", "the brick",
    "leon's", "ikea", "lcbo", "the beer store", "great clips", "first choice haircutters",
    "supercuts", "magicuts", "fantastic sams", "jiffy lube", "mr. lube", "midas", "monro", "kal tire", "goodyear", "ok tire", "uniglobe", "h&r block", "liberty tax",
    "re/max", "royal lepage", "century 21", "keller williams", "coldwell banker", "exp realty",
    "remax", "anytime fitness", "la fitness","goodlife fitness", "planet fitness", "f45",
    "orangetheory", "fit4less", "lifetime fitness", "snap fitness", "pure barre",
    "pearle vision", "specsavers", "lenscrafters", "hakim optical", "fyidoctors", "ups store",
    "fedex", "canada post", "enterprise rent-a-car", "u-haul", "kumon", "sylvan",
    "oxford learning", "mathnasium", "royal bank", "rbc", "td bank", "td canada trust", "scotiabank",
    "bmo", "cibc", "desjardins", "national bank", "pizza nova", "7-eleven", "circle k",
    "petro-canada", "esso", "ultramar", 
}

LOCATOR_PATH_RE = re.compile(r"/(locations?|stores?|store-locator|find-a-store|clinics?|branch(es)?)/[^/]+", re.I)
STORE_NUMBER_RE = re.compile(r"#\s?\d{2,}|\bstore\s?\d{2,}\b", re.I)


# Social media and site-builder hosts. Many unrelated businesses list these as their
# "website", so a shared domain here says nothing about being a chain. A business whose
# only web presence is one of these has no real website (a strong lead for web design).
PLATFORM_DOMAINS = (
    "instagram.com", "facebook.com", "fb.com", "linktr.ee", "tiktok.com", "x.com", "twitter.com",
    "yelp.com", "yelp.ca", "business.site", "1bb.site", "wixsite.com", "square.site", "godaddysites.com",
    "weebly.com", "blogspot.com", "wordpress.com", "carrd.co", "linkin.bio", "booksy.com", "fresha.com",
    "vagaro.com", "google.com", "goo.gl", "g.page", "ubereats.com", "doordash.com", "skipthedishes.com",
)
SHARED_DOMAIN_THRESHOLD = 3  # 2 locations is still a small independent business


def is_platform(domain: str | None) -> bool:
    return bool(domain) and any(domain == p or domain.endswith("." + p) for p in PLATFORM_DOMAINS)


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9&'.\- ]", "", s.lower().replace("’", "'")).strip()


def domain_of(url: str | None) -> str | None:
    if not url:
        return None
    host = urlparse(url if "://" in url else "https://" + url).netloc.lower()
    return host.removeprefix("www.") or None


def chain_reason(name: str, website: str | None, domain_counts: dict[str, int]) -> str | None:
    """Return a short reason if the business looks like a chain, otherwise None."""
    n = _norm(name)
    for brand in KNOWN_CHAINS:
        # Exact or leading match for any brand; anywhere-in-name match only for long,
        # distinctive brands (short ones like "rbc" would cause false positives).
        if n == brand or n.startswith(brand + " ") or (len(brand) >= 8 and re.search(rf"\b{re.escape(brand)}\b", n)):
            return f"known chain: {brand}"
    if STORE_NUMBER_RE.search(name):
        return "store number in name"
    if website and LOCATOR_PATH_RE.search(urlparse(website).path or ""):
        return "website is a store-locator page"
    d = domain_of(website)
    if d and not is_platform(d) and domain_counts.get(d, 0) >= SHARED_DOMAIN_THRESHOLD:
        return f"website shared by {domain_counts[d]} listings"
    return None
