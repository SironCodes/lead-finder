"""Command-line interface. Run `python -m leadfinder --help` for usage."""

import argparse
import csv
import sys
import time

from . import db
from .chains import domain_of, is_platform


def web_presence(website: str | None) -> str:
    """'none', 'social only' (e.g. just an Instagram page), or 'website'."""
    if not website:
        return "none"
    return "social only" if is_platform(domain_of(website)) else "website"


FREE_MAIL = ("gmail.com", "hotmail.com", "hotmail.ca", "yahoo.com", "yahoo.ca", "outlook.com", "live.com",
             "icloud.com", "rogers.com", "bell.net", "sympatico.ca", "msn.com", "me.com", "aol.com")


def email_check(row) -> str:
    """How trustworthy the first email is: matches the site's domain, a free mailbox, or other.

    'check' usually means the address belongs to someone else (a web designer's credit,
    a sister business, a template) and should be confirmed by hand before use.
    """
    if not row["emails"]:
        return ""
    first = row["emails"].split(", ")[0]
    domain = first.split("@")[-1]
    if row["domain"] and (domain == row["domain"] or row["domain"].endswith("." + domain)):
        return "matches site"
    return "free mailbox" if domain in FREE_MAIL else "check"


EXPORT_COLUMNS = ["id", "name", "category", "address", "phone", "web_presence", "website", "emails", "email_check", "email_source",
                  "no_solicit", "rating", "review_count", "is_independent", "chain_reason", "status",
                  "notes", "search_query", "maps_url", "first_seen", "last_seen", "status_changed_at"]


def cmd_search(args):
    from playwright.sync_api import sync_playwright
    from .browser import launch
    from .maps import BlockedError, search

    con = db.connect()
    skip = db.known_place_ids(con) if not args.refresh else set()
    added = 0
    with sync_playwright() as pw:
        context = launch(pw, headless=args.headless)
        try:
            for query in args.queries:
                for listing in search(context, query, args.max, args.headless, skip):
                    db.upsert(con, listing, query)
                    skip.add(listing.place_id)
                    added += 1
        except BlockedError as e:
            print(f"\nStopped: {e}", file=sys.stderr)
        except KeyboardInterrupt:
            print("\nInterrupted; results so far are saved.")
        finally:
            context.close()
    db.reclassify(con)
    print(f"\nSaved {added} business(es). Run `python -m leadfinder emails` next to look up emails.")


def cmd_emails(args):
    from .emails import find_emails

    con = db.connect()
    where = "website IS NOT NULL AND status != 'do_not_contact'"
    if not args.all:
        where += " AND is_independent = 1"
    if not args.recheck:
        where += " AND email_checked_at IS NULL"
    rows = con.execute(f"SELECT id, name, website FROM businesses WHERE {where} ORDER BY id").fetchall()
    print(f"Checking {len(rows)} website(s) for emails...")
    for i, r in enumerate(rows, 1):
        if is_platform(domain_of(r["website"])):
            # Instagram/Facebook etc. block automated visits and do not show emails in page HTML.
            db.save_emails(con, r["id"], {"emails": [], "source_pages": [], "no_solicit": False,
                                          "error": "social/platform page only"})
            print(f"  [{i}/{len(rows)}] {r['name']}: skipped (social media page, no real website)")
            continue
        result = find_emails(r["website"])
        db.save_emails(con, r["id"], result)
        label = ", ".join(result["emails"]) or (f"error: {result['error']}" if result["error"] else "none found")
        flag = "  [site asks for no unsolicited email]" if result["no_solicit"] else ""
        print(f"  [{i}/{len(rows)}] {r['name']}: {label}{flag}")
        time.sleep(1)


def _filtered_rows(con, args):
    where, params = ["1=1"], []
    if not args.include_chains:
        where.append("is_independent = 1")
    if args.with_email:
        where.append("emails IS NOT NULL")
    if args.status:
        where.append("status = ?")
        params.append(args.status)
    if args.query:
        where.append("search_query LIKE ?")
        params.append(f"%{args.query}%")
    rows = con.execute(f"SELECT * FROM businesses WHERE {' AND '.join(where)} ORDER BY id", params).fetchall()
    if args.no_website:
        rows = [r for r in rows if web_presence(r["website"]) != "website"]
    return rows


def cmd_list(args):
    rows = _filtered_rows(db.connect(), args)
    for r in rows:
        tag = "" if r["is_independent"] else f"  (chain? {r['chain_reason']})"
        print(f"{r['id']:>4}  {r['status']:<14} {r['name'][:38]:<38} {(r['emails'] or '-')[:45]}{tag}")
    print(f"\n{len(rows)} row(s).")


def cmd_export(args):
    rows = _filtered_rows(db.connect(), args)
    # utf-8-sig adds a marker so Excel shows non-English names (e.g. Chinese) correctly.
    with open(args.file, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(EXPORT_COLUMNS)
        for r in rows:
            computed = {"web_presence": web_presence(r["website"]), "email_check": email_check(r)}
            w.writerow([computed[c] if c in computed else r[c] for c in EXPORT_COLUMNS])
    print(f"Wrote {len(rows)} row(s) to {args.file}")


def cmd_status(args):
    con = db.connect()
    for row_id in args.ids:
        ok = db.set_status(con, row_id, args.status, args.note)
        print(f"{row_id}: {'updated' if ok else 'not found'}")


def cmd_stats(_args):
    con = db.connect()
    q = lambda sql: con.execute(sql).fetchone()[0]
    print(f"Total businesses:        {q('SELECT COUNT(*) FROM businesses')}")
    print(f"Look independent:        {q('SELECT COUNT(*) FROM businesses WHERE is_independent=1')}")
    print(f"Independent with email:  {q('SELECT COUNT(*) FROM businesses WHERE is_independent=1 AND emails IS NOT NULL')}")
    print(f"Sites saying no-solicit: {q('SELECT COUNT(*) FROM businesses WHERE no_solicit=1')}")
    for r in con.execute("SELECT status, COUNT(*) n FROM businesses GROUP BY status ORDER BY n DESC"):
        print(f"  status {r['status']:<15} {r['n']}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="leadfinder", description="Find independent local businesses and their public emails.")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("search", help="Search Google Maps and save businesses")
    s.add_argument("queries", nargs="+", help='e.g. "bakeries in Waterloo ON"')
    s.add_argument("--max", type=int, default=40, help="max results per query (default 40)")
    s.add_argument("--headless", action="store_true", help="hide the Chrome window")
    s.add_argument("--refresh", action="store_true", help="re-visit places already in the database")
    s.set_defaults(func=cmd_search)

    e = sub.add_parser("emails", help="Look up emails on business websites")
    e.add_argument("--all", action="store_true", help="include businesses flagged as chains")
    e.add_argument("--recheck", action="store_true", help="re-check sites already checked")
    e.set_defaults(func=cmd_emails)

    for name, func, helptext in (("list", cmd_list, "Show saved leads"), ("export", cmd_export, "Export leads to CSV")):
        x = sub.add_parser(name, help=helptext)
        if name == "export":
            x.add_argument("file", help="output .csv path")
        x.add_argument("--include-chains", action="store_true")
        x.add_argument("--with-email", action="store_true", help="only rows with an email")
        x.add_argument("--no-website", action="store_true",
                       help="only businesses with no website or only a social media page")
        x.add_argument("--status", choices=db.STATUSES)
        x.add_argument("--query", help="only rows from searches containing this text")
        x.set_defaults(func=func)

    st = sub.add_parser("status", help="Update lead status, e.g. after you contact them")
    st.add_argument("status", choices=db.STATUSES)
    st.add_argument("ids", type=int, nargs="+")
    st.add_argument("--note")
    st.set_defaults(func=cmd_status)

    sub.add_parser("stats", help="Summary counts").set_defaults(func=cmd_stats)

    args = p.parse_args(argv)
    args.func(args)
