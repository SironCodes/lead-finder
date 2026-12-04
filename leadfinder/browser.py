"""Launches Chrome with a dedicated profile folder, separate from your personal Chrome profile."""

from pathlib import Path

from playwright.sync_api import BrowserContext, Playwright

PROFILE_DIR = Path(__file__).resolve().parent.parent / "chrome-profile"


def launch(pw: Playwright, headless: bool = False) -> BrowserContext:
    """Open (or create on first run) the Lead Finder Chrome profile.

    A "persistent context" stores cookies and settings in PROFILE_DIR, so consent
    choices made once are remembered. Your normal Chrome profile is never touched.
    """
    PROFILE_DIR.mkdir(exist_ok=True)
    kwargs = dict(
        user_data_dir=str(PROFILE_DIR),
        headless=headless,
        viewport={"width": 1280, "height": 900},
        locale="en-CA",
    )
    try:
        # Use the Google Chrome already installed on this Mac.
        return pw.chromium.launch_persistent_context(channel="chrome", **kwargs)
    except Exception:
        # Fall back to Playwright's bundled Chromium (needs: playwright install chromium).
        return pw.chromium.launch_persistent_context(**kwargs)
