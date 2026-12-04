# Lead Finder

Finds local businesses on Google Maps using a dedicated Chrome profile, filters out likely
chains/franchises, collects emails published on each business's own website, and tracks
your outreach status in a local database (`leads.db`).

## Setup (once)

```bash
cd "/Users/sironzhao/Desktop/Lead Finder"
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Uses your installed Google Chrome. The tool's profile lives in `chrome-profile/` and is
completely separate from your personal Chrome profile. Do **not** sign in to a Google account
in it; it does not need one, and keeping it signed out protects your own account.

## Usage

```bash
# 1. Find businesses (a Chrome window opens; leave it alone while it works)
.venv/bin/python -m leadfinder search "bakeries in Waterloo ON" "florists in Kitchener ON" --max 40

# 2. Look up emails on their websites (independent businesses only)
.venv/bin/python -m leadfinder emails

# 3. Review
.venv/bin/python -m leadfinder stats
.venv/bin/python -m leadfinder list --with-email
.venv/bin/python -m leadfinder export leads.csv --with-email

# 4. Track outreach
.venv/bin/python -m leadfinder status contacted 3 7 12 --note "Sent intro email Nov 21"
.venv/bin/python -m leadfinder status do_not_contact 7
```

Statuses: `new`, `contacted`, `replied`, `interested`, `not_interested`, `do_not_contact`.
Re-running a search skips places already saved; `--refresh` re-visits them.

## How "independent" is decided

A best guess (see `leadfinder/chains.py`): a known chain name, a store number in the name,
a store-locator website, or a website shared by 2+ listings in your database marks it as a chain.
It will miss small regional chains (e.g. a bakery with 3 locations) and may occasionally flag
a local business whose name starts with a brand word. Check before contacting. Add local
chains to `KNOWN_CHAINS`.

## Limits and known issues

- **Google's Terms of Service prohibit scraping Maps.** Google may show a CAPTCHA or block your
  IP address. The tool never bypasses a CAPTCHA: in a visible window it pauses so you can solve
  it yourself; with `--headless` it stops. If blocked, wait several hours. Keep runs small.
- Google changes its page layout without notice. If fields come back empty, update `SELECTORS`
  in `leadfinder/maps.py`.
- Email extraction is regex-based. Expect some template or unrelated addresses; review before use.
- Websites that load content only with JavaScript, or that block automated requests, return no emails.

## Legal (Canada / Ontario; not legal advice)

- **CASL** (Canada's Anti-Spam Legislation) covers every commercial email you send. A business
  email that is *conspicuously published* gives implied consent only if the site does not say
  it refuses unsolicited messages **and** your message relates to their business role. The
  `no_solicit` column flags sites containing such a statement: do not email those.
  Every message must identify you, include your contact info, and have a working unsubscribe
  that you honour within 10 business days. Mark opt-outs `do_not_contact`.
- **PIPEDA** generally exempts business contact information used to contact someone about
  their business. Personal-looking addresses (e.g. a Gmail owned by a sole proprietor) are a
  greyer area.
- **US businesses**: CAN-SPAM applies (opt-out based, physical address required).
- Talk to a lawyer before running large-scale outreach.
