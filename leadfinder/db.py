"""SQLite storage for leads. SQLite is a database kept in a single file (leads.db)."""

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .chains import chain_reason, domain_of
from .maps import Listing

DB_PATH = Path(__file__).resolve().parent.parent / "leads.db"

STATUSES = ("new", "contacted", "replied", "interested", "not_interested", "do_not_contact")

SCHEMA = """
CREATE TABLE IF NOT EXISTS businesses (
    id            INTEGER PRIMARY KEY,
    place_id      TEXT UNIQUE NOT NULL,
    name          TEXT NOT NULL,
    category      TEXT,
    address       TEXT,
    phone         TEXT,
    website       TEXT,
    domain        TEXT,
    rating        REAL,
    review_count  INTEGER,
    maps_url      TEXT,
    search_query  TEXT,
    is_independent INTEGER,         -- 1 = looks independent, 0 = looks like a chain
    chain_reason  TEXT,
    emails        TEXT,             -- comma-separated
    email_source  TEXT,             -- page where the first email was found
    no_solicit    INTEGER DEFAULT 0,-- 1 = site says it does not want unsolicited email
    email_checked_at TEXT,
    email_error   TEXT,
    status        TEXT NOT NULL DEFAULT 'new',
    notes         TEXT,
    first_seen    TEXT NOT NULL,
    last_seen     TEXT NOT NULL,
    status_changed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_domain ON businesses(domain);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path: Path = DB_PATH) -> sqlite3.Connection:
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


def known_place_ids(con) -> set[str]:
    return {r[0] for r in con.execute("SELECT place_id FROM businesses")}


def upsert(con, listing: Listing, query: str) -> None:
    ts = now()
    con.execute(
        """INSERT INTO businesses (place_id, name, category, address, phone, website, domain, rating,
                                   review_count, maps_url, search_query, first_seen, last_seen)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(place_id) DO UPDATE SET
             name=excluded.name, category=excluded.category, address=excluded.address,
             phone=excluded.phone, website=excluded.website, domain=excluded.domain,
             rating=excluded.rating, review_count=excluded.review_count, last_seen=excluded.last_seen""",
        (listing.place_id, listing.name, listing.category, listing.address, listing.phone,
         listing.website, domain_of(listing.website), listing.rating, listing.review_count,
         listing.maps_url, query, ts, ts),
    )
    con.commit()


def reclassify(con) -> None:
    """Re-run the chain heuristics over every row (domain counts change as the DB grows)."""
    counts = {r["domain"]: r["n"] for r in con.execute(
        "SELECT domain, COUNT(*) AS n FROM businesses WHERE domain IS NOT NULL GROUP BY domain")}
    for r in con.execute("SELECT id, name, website FROM businesses").fetchall():
        reason = chain_reason(r["name"], r["website"], counts)
        con.execute("UPDATE businesses SET is_independent=?, chain_reason=? WHERE id=?",
                    (0 if reason else 1, reason, r["id"]))
    con.commit()


def save_emails(con, row_id: int, result: dict) -> None:
    con.execute(
        """UPDATE businesses SET emails=?, email_source=?, no_solicit=?, email_error=?, email_checked_at=?
           WHERE id=?""",
        (", ".join(result["emails"]) or None,
         result["source_pages"][0] if result["source_pages"] else None,
         int(result["no_solicit"]), result["error"], now(), row_id),
    )
    con.commit()


def set_status(con, row_id: int, status: str, note: str | None = None) -> bool:
    if status not in STATUSES:
        raise ValueError(f"status must be one of: {', '.join(STATUSES)}")
    cur = con.execute(
        "UPDATE businesses SET status=?, status_changed_at=?, notes=COALESCE(?, notes) WHERE id=?",
        (status, now(), note, row_id))
    con.commit()
    return cur.rowcount == 1
