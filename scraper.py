"""
Discord Member Scraper v4
=========================
Scrapes Discord member profiles from any server channel.
Exports a clean HTML file with clickable usernames (click = copy).

Usage:
    python scraper.py

Dependencies:
    pip install playwright python-dateutil
    playwright install chromium
"""

import asyncio
import json
import os
import re
import random
import shutil
import sqlite3
import warnings
import html as html_module
from datetime import datetime, timezone
from dateutil import parser as dateparser
from playwright.async_api import async_playwright

# Suppress asyncio pipe cleanup noise on Python 3.14+ Windows
warnings.filterwarnings("ignore", message=".*unclosed transport.*")
warnings.filterwarnings("ignore", category=ResourceWarning)

# ─── Directories ──────────────────────────────────────────────
OUTPUT_DIR  = "./output"
DATA_DIR    = "./data"
CONFIG_FILE = os.path.join(DATA_DIR, "config.json")
CACHE_FILE  = os.path.join(DATA_DIR, "cache.json")

# ─── Delays (seconds) — randomised to look human ──────────────
CLICK_DELAY       = (0.8, 1.6)
SCROLL_DELAY      = (0.5, 1.0)
PROFILE_WAIT      = (1.5, 2.5)
CONTEXT_MENU_WAIT = (0.4, 0.8)
CLOSE_DELAY       = (0.3, 0.6)

def r(bounds): return random.uniform(*bounds)


# ══════════════════════════════════════════════════════════════
#  TERMINAL HELPERS
# ══════════════════════════════════════════════════════════════

RESET  = "\033[0m"
BOLD   = "\033[1m"
DIM    = "\033[2m"
CYAN   = "\033[96m"
GREEN  = "\033[92m"
YELLOW = "\033[93m"
RED    = "\033[91m"
PURPLE = "\033[95m"
BLUE   = "\033[94m"

def c(color, text): return f"{color}{text}{RESET}"
def banner():
    print()
    print(c(PURPLE, "  ╔══════════════════════════════════════════════════════╗"))
    print(c(PURPLE, "  ║") + c(BOLD + CYAN, "      DISCORD MEMBER SCRAPER  v4               ") + c(PURPLE, "     ║"))
    print(c(PURPLE, "  ║") + c(DIM,   "      Scrapes profiles & exports to HTML         ") + c(PURPLE, "     ║"))
    print(c(PURPLE, "  ╚══════════════════════════════════════════════════════╝"))
    print()

def section(title):
    print()
    print(c(CYAN, f"  ── {title} " + "─" * max(0, 48 - len(title))))

def ok(msg):     print(c(GREEN,  f"  ✔  {msg}"))
def warn(msg):   print(c(YELLOW, f"  ⚠  {msg}"))
def err(msg):    print(c(RED,    f"  ✖  {msg}"))
def info(msg):   print(c(BLUE,   f"  ℹ  {msg}"))
def step(n, msg):print(c(CYAN,   f"  [{n}] ") + msg)

def ask(prompt, default=None):
    hint = f" [{c(DIM, default)}]" if default else ""
    val = input(f"  {c(BOLD, '→')} {prompt}{hint}: ").strip()
    return val or default or ""

def ask_yn(prompt, default="n"):
    hint = f" [{c(DIM, 'Y/n' if default == 'y' else 'y/N')}]"
    val = input(f"  {c(BOLD, '→')} {prompt}{hint}: ").strip().lower()
    if not val: return default == "y"
    return val in ("y", "yes")


# ══════════════════════════════════════════════════════════════
#  CONFIG & CACHE
# ══════════════════════════════════════════════════════════════

def load_config():
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE) as f: return json.load(f)
    return {}

def save_config(cfg):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(CONFIG_FILE, "w") as f: json.dump(cfg, f, indent=2)

def load_cache():
    if os.path.exists(CACHE_FILE):
        with open(CACHE_FILE) as f: return json.load(f)
    return []

def save_cache(members):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(CACHE_FILE, "w") as f: json.dump(members, f, indent=2, ensure_ascii=False)

def clear_cache():
    if os.path.exists(CACHE_FILE): os.remove(CACHE_FILE)


# ══════════════════════════════════════════════════════════════
#  PERSISTENT DATABASE
# ══════════════════════════════════════════════════════════════

DB_FILE = os.path.join(DATA_DIR, "members.db")

def db_connect():
    os.makedirs(DATA_DIR, exist_ok=True)
    con = sqlite3.connect(DB_FILE)
    con.row_factory = sqlite3.Row
    con.execute("""
        CREATE TABLE IF NOT EXISTS members (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            username      TEXT,
            display_name  TEXT,
            has_nitro     INTEGER DEFAULT 0,
            nitro_type    TEXT,
            nitro_since   TEXT,
            discord_join  TEXT,
            server_join   TEXT,
            has_steam     INTEGER DEFAULT 0,
            steam_name    TEXT,
            roles         TEXT,
            scraped_at    TEXT
        )
    """)
    # unique index on username (non-null) to prevent duplicates
    con.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_username
        ON members (username)
        WHERE username IS NOT NULL
    """)
    con.commit()
    return con

def db_get_seen_keys(con) -> set:
    """Return a set of all known usernames + display_names from the DB."""
    rows = con.execute("SELECT username, display_name FROM members").fetchall()
    seen = set()
    for r in rows:
        if r["username"]:      seen.add(r["username"])
        if r["display_name"]:  seen.add(r["display_name"])
    return seen

def db_insert(con, member: dict):
    """Insert a member. Silently skips if username already exists."""
    try:
        con.execute("""
            INSERT OR IGNORE INTO members
              (username, display_name, has_nitro, nitro_type, nitro_since,
               discord_join, server_join, has_steam, steam_name, roles, scraped_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)
        """, (
            member.get("username"),
            member.get("display_name"),
            1 if member.get("has_nitro") else 0,
            member.get("nitro_type"),
            member.get("nitro_since"),
            member.get("discord_join"),
            member.get("server_join"),
            1 if member.get("has_steam") else 0,
            member.get("steam_name"),
            json.dumps(member.get("roles", [])),
            datetime.now(timezone.utc).isoformat(),
        ))
        con.commit()
    except Exception as e:
        warn(f"DB insert error: {e}")

def db_all_members(con) -> list:
    """Return all members from the DB as a list of dicts."""
    rows = con.execute("""
        SELECT * FROM members ORDER BY id ASC
    """).fetchall()
    result = []
    for r in rows:
        result.append({
            "username":     r["username"],
            "display_name": r["display_name"],
            "has_nitro":    bool(r["has_nitro"]),
            "nitro_type":   r["nitro_type"],
            "nitro_since":  r["nitro_since"],
            "discord_join": r["discord_join"],
            "server_join":  r["server_join"],
            "has_steam":    bool(r["has_steam"]),
            "steam_name":   r["steam_name"],
            "roles":        json.loads(r["roles"] or "[]"),
        })
    return result

def db_count(con) -> int:
    return con.execute("SELECT COUNT(*) FROM members").fetchone()[0]


# ══════════════════════════════════════════════════════════════
#  SETUP WIZARD
# ══════════════════════════════════════════════════════════════

def copy_profile(source_profile: str, scraper_user_data: str) -> bool:
    """
    Copy the source browser profile into the scraper's user-data-dir.
    Only copies once (or if forced). Skips large cache folders to keep it fast.
    Returns True on success.
    """
    SKIP_DIRS = {
        "cache", "code cache", "gpu cache", "shader cache",
        "media cache", "application cache", "service worker",
        "storage", "log", "logs",
    }

    dest = os.path.join(scraper_user_data, "Default")

    if os.path.exists(dest):
        return True  # already copied previously

    info("Copying your browser profile (first time only — this may take a few seconds)...")

    try:
        os.makedirs(scraper_user_data, exist_ok=True)

        def ignore_fn(dir_path, names):
            ignored = set()
            for name in names:
                if name.lower() in SKIP_DIRS:
                    ignored.add(name)
                full = os.path.join(dir_path, name)
                if os.path.isfile(full):
                    try:
                        if os.path.getsize(full) > 50 * 1024 * 1024:  # skip files >50MB
                            ignored.add(name)
                    except: pass
            return ignored

        shutil.copytree(source_profile, dest, ignore=ignore_fn)
        ok("Profile copied successfully — you're already logged in!")
        return True

    except PermissionError as e:
        err(f"Permission denied while copying profile: {e}")
        warn("Make sure Brave is fully closed (check Task Manager) before copying.")
        return False
    except Exception as e:
        err(f"Failed to copy profile: {e}")
        return False


def refresh_cookies(source_profile: str, scraper_user_data: str):
    """
    Re-copy just the cookie and login files from source profile into the scraper profile.
    Use this when the session expires and you need to refresh without a full copy.
    """
    dest = os.path.join(scraper_user_data, "Default")
    COOKIE_FILES = ["Cookies", "Cookies-journal", "Login Data", "Login Data-journal",
                    "Web Data", "Web Data-journal", "Local State"]

    if not os.path.exists(dest):
        return copy_profile(source_profile, scraper_user_data)

    info("Refreshing session cookies from source profile...")
    copied = 0
    for fname in COOKIE_FILES:
        src_file = os.path.join(source_profile, fname)
        dst_file = os.path.join(dest, fname)
        if os.path.exists(src_file):
            try:
                shutil.copy2(src_file, dst_file)
                copied += 1
            except Exception as e:
                warn(f"Could not copy {fname}: {e}")
    ok(f"Refreshed {copied} session files.")


def setup_wizard():
    section("SETUP — Browser Configuration")
    print(c(DIM, "  This only runs once. You can redo it anytime by deleting data/config.json\n"))

    cfg = load_config()

    # ── Step 1: Browser executable ────────────────────────────
    print(c(BOLD, "  Step 1 of 4 — Browser executable"))
    print(c(DIM,  "  This is the brave.exe (or chrome.exe) file on your computer."))
    print(c(DIM,  r"  Default Brave path: C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe" + "\n"))

    current = cfg.get("browser_path", "")
    browser = ask(
        "Paste browser .exe path (press ENTER to keep current)" if current else "Paste browser .exe path",
        current or r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe"
    )
    cfg["browser_path"] = browser.strip('"')
    ok(f"Browser: {cfg['browser_path']}")

    # ── Step 2: Source profile (already logged into Discord) ──
    print()
    print(c(BOLD, "  Step 2 of 4 — Your existing browser profile (the one logged into Discord)"))
    print(c(DIM,  "  This is the profile folder that already has Discord logged in."))
    print(c(DIM,  "  The scraper will COPY this profile so you don't need to log in again."))
    print(c(DIM,  r"  Example: C:\Users\YourName\AppData\Local\BraveSoftware\Brave-Browser\User Data\Profile 1"))
    print(c(DIM,  "  Tip: Open Brave → go to brave://version → look for 'Profile Path'\n"))

    current_p = cfg.get("source_profile", "")
    profile = ask(
        "Paste your profile folder path (press ENTER to keep current)" if current_p else "Paste your profile folder path",
        current_p
    )
    cfg["source_profile"] = profile.strip('"')
    ok(f"Source profile: {cfg['source_profile']}")

    # ── Step 3: Scraper user-data-dir ─────────────────────────
    print()
    print(c(BOLD, "  Step 3 of 4 — Scraper browser folder"))
    print(c(DIM,  "  This is where the scraper's isolated browser instance will live."))
    print(c(DIM,  r"  Default: C:\BraveScraper\S1  (you can change this if running multiple scrapers)"))
    print(c(DIM,  "  Each scraper profile should have its own folder (S1, S2, S3...)\n"))

    current_udd = cfg.get("user_data_dir", r"C:\BraveScraper\S1")
    udd = ask("Scraper folder path (press ENTER to keep default)", current_udd)
    cfg["user_data_dir"] = udd.strip('"')
    ok(f"Scraper folder: {cfg['user_data_dir']}")

    # ── Step 4: Debug port ────────────────────────────────────
    print()
    print(c(BOLD, "  Step 4 of 4 — Remote debugging port"))
    print(c(DIM,  "  Leave this as 9222 unless you're running multiple scrapers at once."))
    print(c(DIM,  "  If running multiple scrapers, use 9222, 9223, 9224... for each one.\n"))

    current_port = str(cfg.get("debug_port", 9222))
    port = ask("Debug port (press ENTER to keep default)", current_port)
    cfg["debug_port"] = int(port) if port.isdigit() else 9222
    ok(f"Debug port: {cfg['debug_port']}")

    save_config(cfg)
    print()
    ok("Config saved to data/config.json")

    # ── Copy profile now ──────────────────────────────────────
    print()
    print(c(BOLD, "  Copying your browser profile into the scraper folder..."))
    print(c(DIM,  "  Make sure Brave is fully closed right now (check Task Manager).\n"))
    input(c(BOLD, "  >>> Press ENTER when Brave is fully closed: "))
    copy_profile(cfg["source_profile"], cfg["user_data_dir"])

    return cfg


# ══════════════════════════════════════════════════════════════
#  USER PROMPTS
# ══════════════════════════════════════════════════════════════

def prompt_target():
    section("TARGET — Which server/channel?")
    print(c(DIM, "  To get IDs: in Discord, go to Settings → Advanced → enable Developer Mode."))
    print(c(DIM, "  Then right-click a server or channel and click 'Copy ID'.\n"))

    server_id  = ask("Server ID  (press ENTER to navigate manually in browser)", "")
    channel_id = ask("Channel ID (press ENTER to skip)", "")
    return {"server_id": server_id, "channel_id": channel_id}


def prompt_filters():
    section("FILTERS — Who do you want to collect?")
    print(c(DIM, "  All filters are optional — just press ENTER to skip any of them.\n"))

    filters = {}

    # Limit
    lim = ask("Max members to scrape (press ENTER for unlimited)", "")
    if lim.isdigit(): filters["limit"] = int(lim)

    # Nitro
    filters["nitro_only"] = ask_yn("Nitro members only?", "n")

    # Steam
    filters["steam_only"] = ask_yn("Only members with Steam connected?", "n")

    # Date created — accepts YYYY or YYYY-MM-DD
    print(c(DIM, "  Date filters accept a year (e.g. 2021) or full date (e.g. 2021-06-15).\n"))
    year_in = ask("Account created IN year (e.g. 2021, ENTER to skip)", "")
    if year_in and year_in.isdigit() and len(year_in) == 4:
        filters["created_year"] = int(year_in)
    else:
        before = ask("Account created BEFORE (YYYY-MM-DD, ENTER to skip)", "")
        if before: filters["created_before"] = before
        after = ask("Account created AFTER  (YYYY-MM-DD, ENTER to skip)", "")
        if after: filters["created_after"] = after

    print()
    print(c(BOLD, "  Summary:"))
    print(f"    Limit        : {filters.get('limit', c(DIM, 'unlimited'))}")
    print(f"    Nitro only   : {c(GREEN, 'YES') if filters.get('nitro_only') else c(DIM, 'no')}")
    print(f"    Steam only   : {c(GREEN, 'YES') if filters.get('steam_only') else c(DIM, 'no')}")
    print(f"    Created year : {filters.get('created_year', c(DIM, 'any'))}")
    print(f"    Created <    : {filters.get('created_before', c(DIM, 'any'))}")
    print(f"    Created >    : {filters.get('created_after',  c(DIM, 'any'))}")

    return filters


# ══════════════════════════════════════════════════════════════
#  PROFILE READING
# ══════════════════════════════════════════════════════════════

def parse_dates(text):
    """Extract up to two dates from a Member Since text block."""
    result = {"discord_join": None, "server_join": None}
    if not text: return result
    parts = re.split(r'[·•|]', text)
    dates = []
    for part in parts:
        matches = re.findall(
            r'(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{1,2},?\s+\d{4}',
            part
        )
        for m in matches:
            try: dates.append(dateparser.parse(m).strftime("%Y-%m-%d"))
            except: pass
    if len(dates) >= 2:
        result["discord_join"] = dates[0]
        result["server_join"]  = dates[1]
    elif len(dates) == 1:
        result["discord_join"] = dates[0]
    return result


async def read_profile(page) -> dict | None:
    """Read data from the open full profile panel."""
    m = {
        "username":     None,
        "display_name": None,
        "has_nitro":    False,
        "nitro_type":   None,
        "nitro_since":  None,
        "discord_join": None,
        "server_join":  None,
        "has_steam":    False,
        "steam_name":   None,
        "roles":        [],
    }

    # Find the profile panel
    panel = None
    for sel in [
        '[class*="userProfileModal"]',
        '[class*="userProfileOuter"]',
        '[class*="profilePanel"]',
        '[class*="userPopout"]',
        'div[role="dialog"]',
    ]:
        try:
            el = page.locator(sel).first
            if await el.is_visible(timeout=1200):
                panel = el
                break
        except: continue

    if not panel:
        return None

    await asyncio.sleep(0.6)

    # Full text fallback
    full_text = ""
    try: full_text = await panel.text_content() or ""
    except: pass

    # ── Display name ─────────────────────────────────────────
    # From DevTools: div[class*="displayName__"] inside div[class*="displayNameRow__"]
    for sel in [
        '[class*="displayNameRow__"] [class*="displayName__"]',
        '[class*="displayName__"]',
        '[class*="nickname__"]',
    ]:
        try:
            el = panel.locator(sel).first
            if await el.is_visible(timeout=300):
                t = (await el.text_content() or "").strip()
                if t:
                    m["display_name"] = t
                    break
        except: continue

    # ── Username (handle) ─────────────────────────────────────
    # From DevTools: span[class*="userTagUsername__"] inside div[class*="userTag__"]
    # inside div[class*="usernameAndPronounsRow__"]
    for sel in [
        '[class*="usernameAndPronounsRow__"] span[class*="userTagUsername__"]',
        '[class*="userTag__"] span[class*="userTagUsername__"]',
        'span[class*="userTagUsername__"]',
        '[class*="usernameAndPronounsRow__"] [class*="userTag__"] span',
    ]:
        try:
            el = panel.locator(sel).first
            if await el.is_visible(timeout=300):
                t = (await el.text_content() or "").strip()
                if t and len(t) > 1:
                    m["username"] = t
                    break
        except: continue

    # Fallback: parse raw text — display name is line 1, username is line 2
    if not m["display_name"] or not m["username"]:
        lines = [l.strip() for l in full_text.split('\n') if l.strip()]
        skip_starts = ("Member", "Roles", "Note", "Message", "Mutual", "Add", "Block",
                       "ONLINE", "OFFLINE", "IDLE", "DND", "Edit Profile", "Shop")
        clean = [l for l in lines if not any(l.startswith(s) for s in skip_starts) and len(l) > 1]
        if not m["display_name"] and clean:
            m["display_name"] = clean[0]
        if not m["username"] and len(clean) > 1 and clean[1] != m["display_name"]:
            m["username"] = clean[1]

    # ── Nitro ─────────────────────────────────────────────────
    # Strategy: scan EVERY element's aria-label for "Subscriber since"
    # This is the most stable signal Discord exposes — class names change, aria-labels don't.

    nitro_since = None  # e.g. "5/22/25"

    # Method 1: any element anywhere in panel with aria-label containing "Subscriber since"
    try:
        sub_els = panel.locator('[aria-label*="Subscriber since"], [aria-label*="subscriber since"]')
        count = await sub_els.count()
        for i in range(count):
            aria = (await sub_els.nth(i).get_attribute("aria-label") or "").strip()
            if aria:
                m["has_nitro"] = True
                # Extract the date e.g. "Subscriber since 5/22/25" → "5/22/25"
                since_match = re.search(r'[Ss]ubscriber since (.+)', aria)
                if since_match:
                    nitro_since = since_match.group(1).strip()
                break
    except: pass

    # Method 2: scan ALL aria-labels on ALL elements for nitro/subscriber signals
    if not m["has_nitro"]:
        try:
            all_els = panel.locator('[aria-label]')
            count = await all_els.count()
            for i in range(count):
                aria = (await all_els.nth(i).get_attribute("aria-label") or "").lower()
                if "nitro" in aria or "subscriber" in aria or "premium" in aria:
                    m["has_nitro"] = True
                    if "since" in aria:
                        since_match = re.search(r'since (.+)', aria)
                        if since_match:
                            nitro_since = since_match.group(1).strip()
                    break
        except: pass

    # Method 3: badge container — check innerHTML + text
    if not m["has_nitro"]:
        try:
            badges = panel.locator('[aria-label="User Badges"], [class*="badges__"], [class*="profileBadges__"]').first
            if await badges.is_visible(timeout=400):
                badge_html = (await badges.evaluate("el => el.innerHTML") or "").lower()
                badge_text = (await badges.text_content() or "").lower()
                if "nitro" in badge_html or "nitro" in badge_text or "premium" in badge_html:
                    m["has_nitro"] = True
        except: pass

    # Method 4: scan all img src/alt/aria-label for nitro assets
    if not m["has_nitro"]:
        try:
            imgs = panel.locator('img')
            for i in range(await imgs.count()):
                src  = (await imgs.nth(i).get_attribute("src")         or "").lower()
                alt  = (await imgs.nth(i).get_attribute("alt")         or "").lower()
                aria = (await imgs.nth(i).get_attribute("aria-label")  or "").lower()
                combined = f"{src} {alt} {aria}"
                if "nitro" in combined or "premium" in combined or "subscriber" in combined:
                    m["has_nitro"] = True
                    break
        except: pass

    # Method 5: full text fallback — last resort
    if not m["has_nitro"] and "nitro" in full_text.lower():
        m["has_nitro"] = True

    # ── Nitro tier + since date ────────────────────────────────
    if m["has_nitro"]:
        # Try to get tier from full panel text
        tier_match = re.search(
            r'nitro\s*(platinum|classic|basic|boosting)?',
            full_text, re.IGNORECASE
        )
        if tier_match and tier_match.group(1):
            m["nitro_type"] = "Nitro " + tier_match.group(1).title()
        else:
            m["nitro_type"] = "Nitro"

        # Parse nitro_since date into a clean format if found
        if nitro_since:
            try:
                parsed_since = dateparser.parse(nitro_since)
                m["nitro_since"] = parsed_since.strftime("%Y-%m-%d")
            except:
                m["nitro_since"] = nitro_since  # store raw if parse fails
        else:
            # Try one more time from full text
            since_match = re.search(r'[Ss]ubscriber since ([A-Za-z0-9/,\s]+)', full_text)
            if since_match:
                try:
                    parsed_since = dateparser.parse(since_match.group(1).strip())
                    m["nitro_since"] = parsed_since.strftime("%Y-%m-%d")
                except:
                    m["nitro_since"] = since_match.group(1).strip()
            else:
                m["nitro_since"] = None

    # ── Member Since / dates ──────────────────────────────────
    dates_found = False
    for sel in ['[class*="memberSince"]', '[class*="userInfoSection"]']:
        try:
            el = panel.locator(sel).first
            if await el.is_visible(timeout=300):
                t = (await el.text_content() or "").strip()
                d = parse_dates(t)
                if d["discord_join"] or d["server_join"]:
                    m["discord_join"] = d["discord_join"]
                    m["server_join"]  = d["server_join"]
                    dates_found = True; break
        except: continue

    if not dates_found:
        try:
            heading = panel.locator('text="Member Since"').first
            if await heading.is_visible(timeout=300):
                parent_text = (await heading.locator('..').text_content() or "")
                d = parse_dates(parent_text.replace("Member Since", ""))
                m["discord_join"] = d["discord_join"]
                m["server_join"]  = d["server_join"]
        except: pass

    if not dates_found and "Member Since" in full_text:
        idx = full_text.index("Member Since")
        d = parse_dates(full_text[idx:idx+200].replace("Member Since", ""))
        m["discord_join"] = d["discord_join"]
        m["server_join"]  = d["server_join"]

    # ── Steam connection ──────────────────────────────────────
    # Look in Connections section for Steam icon/text
    try:
        conn_selectors = [
            '[class*="connectedAccounts"]',
            '[class*="connections"]',
            '[class*="userInfoSection"]',
        ]
        for sel in conn_selectors:
            el = panel.locator(sel).first
            try:
                if await el.is_visible(timeout=400):
                    conn_text = (await el.text_content() or "").lower()
                    conn_html = await el.evaluate("el => el.innerHTML")

                    if "steam" in conn_text or "steam" in conn_html.lower():
                        m["has_steam"] = True
                        # Try to get steam username
                        steam_el = el.locator('[class*="connection"]:has-text("Steam"), [aria-label*="Steam"]').first
                        try:
                            if await steam_el.is_visible(timeout=300):
                                st = (await steam_el.text_content() or "").strip()
                                m["steam_name"] = re.sub(r'[Ss]team', '', st).strip() or None
                        except: pass

                        # Also look for steam in img src
                        if not m["steam_name"]:
                            imgs = el.locator('img')
                            for i in range(await imgs.count()):
                                src = await imgs.nth(i).get_attribute("src") or ""
                                if "steam" in src.lower():
                                    # Get the sibling text
                                    try:
                                        parent = imgs.nth(i).locator('..')
                                        t = (await parent.text_content() or "").strip()
                                        if t: m["steam_name"] = t
                                    except: pass
                                    break
                        break
            except: continue
    except: pass

    # Fallback: check full text for steam
    if not m["has_steam"] and "steam" in full_text.lower():
        m["has_steam"] = True

    # ── Roles ─────────────────────────────────────────────────
    for sel in [
        '[class*="rolePill"]',
        '[class*="userProfileRole"]',
        '[class*="role_"]:not([class*="roleIcon"]):not([class*="addButton"])',
    ]:
        try:
            els = panel.locator(sel)
            count = await els.count()
            if count > 0:
                for i in range(count):
                    t = (await els.nth(i).text_content() or "").strip()
                    if t and t != "+" and t.lower() not in ("roles", "add roles", "no roles") and len(t) > 1:
                        m["roles"].append(t)
                if m["roles"]: break
        except: continue

    m["roles"] = list(dict.fromkeys(m["roles"]))

    # Must have at least one field to be useful
    if not any([m["username"], m["display_name"], m["discord_join"], m["has_nitro"]]):
        return None

    return m


# ══════════════════════════════════════════════════════════════
#  BROWSER HELPERS
# ══════════════════════════════════════════════════════════════

async def ensure_member_sidebar(page):
    for sel in ['[class*="members_"]', '[data-list-id="members"]', '[class*="membersList"]']:
        try:
            if await page.locator(sel).first.is_visible(timeout=800): return True
        except: continue
    for sel in ['[aria-label="Show Member List"]', 'button[aria-label*="Member"]']:
        try:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=800):
                await btn.click(); await asyncio.sleep(1); return True
        except: continue
    return False


async def scroll_member_list(page, px=350):
    for sel in ['[class*="members_"]', '[data-list-id="members"]', '[class*="membersList"]']:
        try:
            el = page.locator(sel).first
            if await el.is_visible(timeout=400):
                await el.hover()
                await page.mouse.wheel(0, px)
                return True
        except: continue
    return False


async def open_profile_menu(page, el) -> bool:
    try:
        await el.click(button="right", timeout=3000)
        await asyncio.sleep(r(CONTEXT_MENU_WAIT))

        for sel in [
            '[role="menuitem"]:has-text("Profile")',
            '[id*="user-context-user-profile"]',
            '[role="menuitem"] >> text=Profile',
            'div[role="menu"] div:has-text("Profile")',
        ]:
            try:
                item = page.locator(sel).first
                if await item.is_visible(timeout=1200):
                    await item.click()
                    await asyncio.sleep(r(PROFILE_WAIT))
                    return True
            except: continue

        await page.keyboard.press("Escape"); await asyncio.sleep(0.3)
        return False
    except:
        try: await page.keyboard.press("Escape")
        except: pass
        return False


async def close_profile(page):
    await page.keyboard.press("Escape"); await asyncio.sleep(r(CLOSE_DELAY))
    await page.keyboard.press("Escape"); await asyncio.sleep(0.2)


# ══════════════════════════════════════════════════════════════
#  SCRAPING LOOP
# ══════════════════════════════════════════════════════════════

async def scrape(page, filters: dict) -> list:
    limit = filters.get("limit") or float("inf")
    results = []
    # Seed seen set from DB keys passed in via filters so we skip known members
    seen = set(filters.get("_seen_keys") or [])
    empty_scrolls = 0
    scroll_n = 0

    section("SCRAPING")
    info(f"Limit: {int(limit) if limit != float('inf') else 'unlimited'}")
    info(f"Filters: Nitro={filters.get('nitro_only', False)}, Steam={filters.get('steam_only', False)}")
    if seen:
        info(f"Skipping {len(seen)} already-known members from DB")
    print(c(DIM, "  Press Ctrl+C to stop early — progress is saved every 10 members.\n"))

    MEMBER_SELS = [
        '[class*="members_"] [class*="member_"]:not([class*="group"])',
        '[data-list-id="members"] [class*="member"]:not([class*="group"])',
        '[class*="membersList"] [class*="memberInner"]',
    ]

    while len(results) < limit:
        # Get visible member elements
        member_els = None
        for sel in MEMBER_SELS:
            try:
                els = page.locator(sel)
                if await els.count() > 0:
                    member_els = els; break
            except: continue

        if not member_els:
            empty_scrolls += 1
            if empty_scrolls >= 6: err("Can't find member list — stopping."); break
            await asyncio.sleep(2); continue

        count = await member_els.count()
        new_this_round = 0

        for i in range(count):
            if len(results) >= limit: break

            try:
                el = member_els.nth(i)
                if not await el.is_visible(): continue

                raw = (await el.text_content() or "").strip()
                if not raw or len(raw) < 2: continue
                if re.match(r'^(ONLINE|OFFLINE|IDLE|DND)\s*[—\-]\s*\d+', raw, re.IGNORECASE): continue

                key = raw[:60]
                if key in seen: continue

                # ── Fast pre-check: try to get username/display name from the
                #    sidebar element BEFORE clicking, using aria-label or
                #    child span text. If it matches a known key → skip entirely.
                sidebar_hint = None
                try:
                    # Most reliable: aria-label on the member row itself
                    # e.g. aria-label="Username, Online"
                    aria = (await el.get_attribute("aria-label") or "").strip()
                    if aria:
                        # Strip status suffix — "SomeUser, Online" → "SomeUser"
                        sidebar_hint = re.split(r',\s*', aria)[0].strip()

                    # Fallback: look for a dedicated username span inside the row
                    if not sidebar_hint:
                        for span_sel in [
                            '[class*="username_"]',
                            '[class*="name_"]',
                            'span[class*="nameAndDecorators"]',
                        ]:
                            span = el.locator(span_sel).first
                            try:
                                if await span.is_visible(timeout=200):
                                    t = (await span.text_content() or "").strip()
                                    if t: sidebar_hint = t; break
                            except: continue
                except: pass

                # If we got a hint and it's already known — skip without clicking
                if sidebar_hint and sidebar_hint in seen:
                    seen.add(key)  # also mark the raw key
                    continue

                opened = await open_profile_menu(page, el)
                if not opened:
                    seen.add(key); continue

                data = await read_profile(page)

                if data:
                    uid = data.get("username") or data.get("display_name") or key
                    if uid in seen:
                        await close_profile(page); await asyncio.sleep(r(CLICK_DELAY)); continue

                    seen.add(uid); seen.add(key)

                    # ── Apply filters ──
                    if filters.get("nitro_only") and not data["has_nitro"]:
                        await close_profile(page); await asyncio.sleep(r(CLICK_DELAY)); continue

                    if filters.get("steam_only") and not data["has_steam"]:
                        await close_profile(page); await asyncio.sleep(r(CLICK_DELAY)); continue

                    if filters.get("created_year") and data.get("discord_join"):
                        try:
                            d = dateparser.parse(data["discord_join"])
                            if d.year != filters["created_year"]:
                                await close_profile(page); await asyncio.sleep(r(CLICK_DELAY)); continue
                        except: pass

                    if filters.get("created_before") and data.get("discord_join"):
                        try:
                            d = dateparser.parse(data["discord_join"]).replace(tzinfo=timezone.utc)
                            cut = dateparser.parse(filters["created_before"]).replace(tzinfo=timezone.utc)
                            if d >= cut:
                                await close_profile(page); await asyncio.sleep(r(CLICK_DELAY)); continue
                        except: pass

                    if filters.get("created_after") and data.get("discord_join"):
                        try:
                            d = dateparser.parse(data["discord_join"]).replace(tzinfo=timezone.utc)
                            cut = dateparser.parse(filters["created_after"]).replace(tzinfo=timezone.utc)
                            if d <= cut:
                                await close_profile(page); await asyncio.sleep(r(CLICK_DELAY)); continue
                        except: pass

                    results.append(data)
                    new_this_round += 1

                    # Live output
                    name  = data.get("display_name") or data.get("username") or "?"
                    uname = data.get("username") or ""
                    nitro_label = data.get("nitro_type") or "Nitro"
                    nitro_since_label = f" (since {data['nitro_since']})" if data.get("nitro_since") else ""
                    n_tag = c(PURPLE, f" ✦{nitro_label}{nitro_since_label}") if data["has_nitro"] else ""
                    s_tag = c(BLUE,   " 🎮Steam")               if data["has_steam"] else ""
                    d_tag = c(DIM,    f" {data['discord_join']}") if data["discord_join"] else ""
                    print(f"  {c(BOLD, str(len(results)).rjust(4))}  {c(GREEN, name)} {c(DIM, uname)}{n_tag}{s_tag}{d_tag}")

                    if len(results) % 10 == 0:
                        save_cache(results)
                        info(f"Progress saved ({len(results)} members)")
                else:
                    seen.add(key)

                await close_profile(page)
                await asyncio.sleep(r(CLICK_DELAY))

            except Exception:
                try: await close_profile(page)
                except: pass
                continue

        if new_this_round == 0:
            empty_scrolls += 1
            if empty_scrolls >= 8:
                info("No new members found — stopping."); break
        else:
            empty_scrolls = 0

        if len(results) < limit:
            await scroll_member_list(page)
            scroll_n += 1
            if scroll_n % 10 == 0:
                info(f"Scrolled {scroll_n} times — {len(results)} members so far")
            await asyncio.sleep(r(SCROLL_DELAY))

    return results


# ══════════════════════════════════════════════════════════════
#  HTML EXPORT
# ══════════════════════════════════════════════════════════════

def build_html(members: list, meta: dict) -> str:
    ts = meta.get("scraped_at", "")[:10]

    rows = ""
    for m in members:
        uname      = html_module.escape(m.get("username")     or "")
        dname      = html_module.escape(m.get("display_name") or "")
        nitro_type = html_module.escape(m.get("nitro_type")   or "")
        created    = html_module.escape(m.get("discord_join") or "—")
        joined     = html_module.escape(m.get("server_join")  or "—")
        steam_name = html_module.escape(m.get("steam_name")   or "")

        nitro_since_str = html_module.escape(m.get("nitro_since") or "")
        nitro_since_tag = f'<br><span class="nitro-since">since {nitro_since_str}</span>' if nitro_since_str else ""
        nitro_cell = (
            f'<span class="badge nitro">✦ {nitro_type or "Nitro"}</span>{nitro_since_tag}'
            if m.get("has_nitro") else '<span class="dim">—</span>'
        )
        steam_cell = (
            f'<span class="badge steam">🎮 {steam_name or "Yes"}</span>'
            if m.get("has_steam") else '<span class="dim">—</span>'
        )

        # Username cell: show the handle. If we only have display name, show that with a note.
        uname_display = uname if uname else f'[{dname}]'
        copy_val = uname if uname else dname

        rows += f"""
        <tr>
          <td>
            <span class="username" onclick="copyUsername(this)" title="Click to copy username"
                  data-username="{html_module.escape(copy_val)}">{html_module.escape(uname_display)}</span>
          </td>
          <td>{dname}</td>
          <td>{nitro_cell}</td>
          <td>{created}</td>
          <td>{joined}</td>
          <td>{steam_cell}</td>
        </tr>"""

    total = len(members)
    nitro_count = sum(1 for m in members if m.get("has_nitro"))
    steam_count = sum(1 for m in members if m.get("has_steam"))

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>Discord Members — {ts}</title>
  <meta name="viewport" content="width=device-width, initial-scale=1.0"/>
  <style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500&display=swap');

    :root {{
      --bg:       #1a1a2e;
      --surface:  #16213e;
      --surface2: #1e2a4a;
      --border:   rgba(255,255,255,0.07);
      --blurple:  #5865F2;
      --green:    #57F287;
      --yellow:   #FEE75C;
      --red:      #ED4245;
      --nitro:    #F47FFF;
      --steam:    #66C0F4;
      --text:     #e2e8f0;
      --muted:    #8892b0;
      --dim:      #4a5568;
    }}

    * {{ box-sizing: border-box; margin: 0; padding: 0; }}

    body {{
      background: var(--bg);
      color: var(--text);
      font-family: 'Inter', sans-serif;
      font-size: 14px;
      line-height: 1.5;
      min-height: 100vh;
    }}

    header {{
      background: var(--surface);
      border-bottom: 1px solid var(--border);
      padding: 20px 32px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      position: sticky;
      top: 0;
      z-index: 100;
      backdrop-filter: blur(12px);
    }}

    .logo {{
      display: flex;
      align-items: center;
      gap: 12px;
    }}

    .logo-icon {{
      width: 36px; height: 36px;
      background: var(--blurple);
      border-radius: 10px;
      display: flex; align-items: center; justify-content: center;
    }}

    h1 {{ font-size: 17px; font-weight: 700; }}
    .subtitle {{ font-size: 12px; color: var(--muted); margin-top: 2px; }}

    .stats {{
      display: flex; gap: 20px;
    }}

    .stat {{
      text-align: center;
    }}

    .stat-value {{
      font-size: 22px; font-weight: 700;
      font-family: 'JetBrains Mono', monospace;
    }}

    .stat-label {{
      font-size: 11px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.05em;
    }}

    .stat-value.blurple {{ color: var(--blurple); }}
    .stat-value.nitro   {{ color: var(--nitro); }}
    .stat-value.steam   {{ color: var(--steam); }}

    .toolbar {{
      padding: 16px 32px;
      display: flex;
      gap: 12px;
      align-items: center;
    }}

    .search-wrap {{
      position: relative;
      flex: 1;
      max-width: 320px;
    }}

    .search-icon {{
      position: absolute;
      left: 12px; top: 50%;
      transform: translateY(-50%);
      color: var(--muted);
      pointer-events: none;
    }}

    input[type="text"] {{
      width: 100%;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 8px;
      color: var(--text);
      padding: 8px 12px 8px 36px;
      font-size: 13px;
      font-family: inherit;
      outline: none;
      transition: border-color 0.15s;
    }}

    input[type="text"]:focus {{ border-color: var(--blurple); }}
    input[type="text"]::placeholder {{ color: var(--dim); }}

    .filter-row {{
      display: flex; gap: 8px;
    }}

    .filter-btn {{
      background: var(--surface);
      border: 1px solid var(--border);
      color: var(--muted);
      border-radius: 8px;
      padding: 7px 14px;
      font-size: 12px;
      cursor: pointer;
      transition: all 0.15s;
      font-family: inherit;
    }}

    .filter-btn:hover   {{ border-color: var(--blurple); color: var(--text); }}
    .filter-btn.active  {{ background: var(--blurple); border-color: var(--blurple); color: #fff; }}

    main {{ padding: 0 32px 48px; }}

    .table-wrap {{
      border: 1px solid var(--border);
      border-radius: 12px;
      overflow: hidden;
    }}

    table {{
      width: 100%;
      border-collapse: collapse;
    }}

    thead tr {{
      background: var(--surface2);
    }}

    th {{
      padding: 12px 16px;
      text-align: left;
      font-size: 11px;
      font-weight: 600;
      color: var(--muted);
      text-transform: uppercase;
      letter-spacing: 0.06em;
      border-bottom: 1px solid var(--border);
    }}

    tbody tr {{
      border-bottom: 1px solid var(--border);
      transition: background 0.1s;
    }}

    tbody tr:last-child {{ border-bottom: none; }}
    tbody tr:hover {{ background: rgba(255,255,255,0.03); }}

    td {{
      padding: 11px 16px;
      vertical-align: middle;
    }}

    .username {{
      font-family: 'JetBrains Mono', monospace;
      font-size: 13px;
      color: var(--blurple);
      cursor: pointer;
      transition: color 0.15s;
      user-select: none;
    }}

    .username:hover {{
      color: #7289da;
      text-decoration: underline;
    }}

    .username.copied {{
      color: var(--green) !important;
    }}

    .badge {{
      display: inline-flex;
      align-items: center;
      gap: 4px;
      padding: 3px 10px;
      border-radius: 20px;
      font-size: 11px;
      font-weight: 600;
    }}

    .badge.nitro {{ background: rgba(244,127,255,0.15); color: var(--nitro); }}
    .badge.steam {{ background: rgba(102,192,244,0.12); color: var(--steam); }}
    .nitro-since {{ font-size: 10px; color: var(--muted); font-family: 'JetBrains Mono', monospace; margin-top: 2px; display: block; }}

    .dim {{ color: var(--dim); }}

    .date {{ font-size: 12px; color: var(--muted); font-family: 'JetBrains Mono', monospace; }}

    .empty {{
      text-align: center;
      padding: 64px;
      color: var(--muted);
    }}

    /* Toast */
    #toast {{
      position: fixed;
      bottom: 24px;
      left: 50%;
      transform: translateX(-50%) translateY(80px);
      background: var(--surface2);
      border: 1px solid var(--border);
      color: var(--text);
      padding: 10px 20px;
      border-radius: 10px;
      font-size: 13px;
      font-weight: 500;
      pointer-events: none;
      transition: transform 0.25s ease, opacity 0.25s ease;
      opacity: 0;
      z-index: 999;
    }}

    #toast.show {{
      transform: translateX(-50%) translateY(0);
      opacity: 1;
    }}

    ::-webkit-scrollbar {{ width: 6px; }}
    ::-webkit-scrollbar-track {{ background: transparent; }}
    ::-webkit-scrollbar-thumb {{ background: rgba(255,255,255,0.1); border-radius: 3px; }}

    .hidden {{ display: none !important; }}
  </style>
</head>
<body>

<header>
  <div class="logo">
    <div class="logo-icon">
      <svg width="20" height="16" viewBox="0 0 24 18" fill="white">
        <path d="M20.317 1.492a19.7 19.7 0 0 0-4.885-1.515.074.074 0 0 0-.079.037c-.21.375-.444.864-.608 1.25a18.27 18.27 0 0 0-5.487 0 12.64 12.64 0 0 0-.617-1.25.077.077 0 0 0-.079-.037A19.7 19.7 0 0 0 3.677 1.492a.07.07 0 0 0-.032.027C.533 6.093-.32 10.555.099 14.961a.082.082 0 0 0 .031.057 19.9 19.9 0 0 0 5.993 3.03.078.078 0 0 0 .084-.028 14.09 14.09 0 0 0 1.226-1.994.076.076 0 0 0-.041-.106 13.107 13.107 0 0 1-1.872-.892.077.077 0 0 1-.008-.128 10.2 10.2 0 0 0 .372-.292.074.074 0 0 1 .077-.01c3.928 1.793 8.18 1.793 12.062 0a.074.074 0 0 1 .078.01c.12.098.246.198.373.292a.077.077 0 0 1-.006.127 12.299 12.299 0 0 1-1.873.892.077.077 0 0 0-.041.107c.36.698.772 1.362 1.225 1.993a.076.076 0 0 0 .084.028 19.839 19.839 0 0 0 6.002-3.03.077.077 0 0 0 .032-.054c.5-5.177-.838-9.674-3.549-13.66a.061.061 0 0 0-.031-.03z"/>
      </svg>
    </div>
    <div>
      <h1>Discord Members</h1>
      <div class="subtitle">Scraped {ts} — {total} members</div>
    </div>
  </div>
  <div class="stats">
    <div class="stat">
      <div class="stat-value blurple">{total}</div>
      <div class="stat-label">Total</div>
    </div>
    <div class="stat">
      <div class="stat-value nitro">{nitro_count}</div>
      <div class="stat-label">Nitro</div>
    </div>
    <div class="stat">
      <div class="stat-value steam">{steam_count}</div>
      <div class="stat-label">Steam</div>
    </div>
  </div>
</header>

<div class="toolbar">
  <div class="search-wrap">
    <svg class="search-icon" width="14" height="14" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2">
      <circle cx="11" cy="11" r="8"/><path d="m21 21-4.35-4.35"/>
    </svg>
    <input type="text" id="search" placeholder="Search usernames..." oninput="filterTable()" />
  </div>
  <div class="filter-row">
    <button class="filter-btn" onclick="toggleFilter('nitro')">✦ Nitro only</button>
    <button class="filter-btn" onclick="toggleFilter('steam')">🎮 Steam only</button>
    <button class="filter-btn" onclick="resetFilters()">Reset</button>
  </div>
</div>

<main>
  <div class="table-wrap">
    <table id="members-table">
      <thead>
        <tr>
          <th>Username</th>
          <th>Display Name</th>
          <th>Nitro</th>
          <th>Account Created</th>
          <th>Joined Server</th>
          <th>Steam</th>
        </tr>
      </thead>
      <tbody id="tbody">
        {rows}
      </tbody>
    </table>
    <div class="empty hidden" id="empty">No members match your filters.</div>
  </div>
</main>

<div id="toast"></div>

<script>
  let activeFilters = {{}};

  function copyUsername(el) {{
    // Always copy the actual username (e.g. user#0 or handle), NOT the display name
    const u = el.dataset.username || el.dataset.display || el.textContent;
    navigator.clipboard.writeText(u).then(() => {{
      el.classList.add('copied');
      showToast('Copied: ' + u);
      setTimeout(() => el.classList.remove('copied'), 1500);
    }});
  }}

  function showToast(msg) {{
    const t = document.getElementById('toast');
    t.textContent = msg;
    t.classList.add('show');
    clearTimeout(t._timeout);
    t._timeout = setTimeout(() => t.classList.remove('show'), 2000);
  }}

  function toggleFilter(key) {{
    activeFilters[key] = !activeFilters[key];
    document.querySelectorAll('.filter-btn').forEach(btn => {{
      if (btn.textContent.toLowerCase().includes(key)) {{
        btn.classList.toggle('active', !!activeFilters[key]);
      }}
    }});
    filterTable();
  }}

  function resetFilters() {{
    activeFilters = {{}};
    document.querySelectorAll('.filter-btn').forEach(b => b.classList.remove('active'));
    document.getElementById('search').value = '';
    filterTable();
  }}

  function filterTable() {{
    const q = document.getElementById('search').value.toLowerCase();
    const rows = document.querySelectorAll('#tbody tr');
    let visible = 0;

    // Collect which badge filters are active
    const badgeFilters = Object.keys(activeFilters).filter(k => activeFilters[k]);

    rows.forEach(row => {{
      const username = (row.querySelector('.username')?.dataset.username || '').toLowerCase();
      const dname    = (row.cells[1]?.textContent || '').toLowerCase();
      const hasNitro = row.querySelector('.badge.nitro') !== null;
      const hasSteam = row.querySelector('.badge.steam') !== null;

      const matchSearch = !q || username.includes(q) || dname.includes(q);

      // OR logic: if any filter is active, show rows that match AT LEAST ONE active filter
      let matchFilters = true;
      if (badgeFilters.length > 0) {{
        matchFilters = false;
        if (activeFilters.nitro && hasNitro) matchFilters = true;
        if (activeFilters.steam && hasSteam) matchFilters = true;
      }}

      const show = matchSearch && matchFilters;
      row.classList.toggle('hidden', !show);
      if (show) visible++;
    }});

    document.getElementById('empty').classList.toggle('hidden', visible > 0);
  }}
</script>
</body>
</html>"""


# ══════════════════════════════════════════════════════════════
#  MAIN
# ══════════════════════════════════════════════════════════════

async def main():
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    os.makedirs(DATA_DIR, exist_ok=True)

    banner()

    # ── DB ──
    con = db_connect()
    total_stored = db_count(con)
    if total_stored > 0:
        info(f"Database: {c(BOLD, str(total_stored))} members stored from previous sessions")

    # ── Config ──
    cfg = load_config()
    if not cfg or not cfg.get("browser_path") or not cfg.get("source_profile"):
        cfg = setup_wizard()
    else:
        section("CONFIG")
        ok(f"Browser      : {cfg['browser_path']}")
        ok(f"Source profile: {cfg['source_profile']}")
        ok(f"Scraper folder: {cfg.get('user_data_dir', 'not set')}")
        ok(f"Debug port   : {cfg.get('debug_port', 9222)}")
        print()
        print(c(DIM, "  Options:"))
        print(c(DIM, "  [1] Keep these settings and continue"))
        print(c(DIM, "  [2] Change settings"))
        print(c(DIM, "  [3] Refresh cookies from source profile (use if session expired)\n"))
        choice = ask("Choice", "1")
        if choice == "2":
            cfg = setup_wizard()
        elif choice == "3":
            section("REFRESHING COOKIES")
            warn("Make sure BOTH Brave windows are fully closed before refreshing.")
            input(c(BOLD, "  >>> Press ENTER when all Brave windows are closed: "))
            refresh_cookies(cfg["source_profile"], cfg["user_data_dir"])

    # ── Ensure profile is copied ──
    user_data_dir = cfg.get("user_data_dir", r"C:\BraveScraper\S1")
    profile_dest  = os.path.join(user_data_dir, "Default")
    if not os.path.exists(profile_dest):
        section("FIRST TIME — Copying your browser profile")
        warn("Make sure Brave is fully closed (check Task Manager) before we copy the profile.")
        input(c(BOLD, "  >>> Press ENTER when all Brave windows are closed: "))
        success = copy_profile(cfg["source_profile"], user_data_dir)
        if not success:
            err("Could not copy profile. Check the error above and try again.")
            return

    # ── Filters ──
    filters = prompt_filters()

    # ── Target ──
    target = prompt_target()

    # ── Cache (mid-session resume) ──
    cached = load_cache()
    if cached:
        section("CACHE FOUND")
        info(f"{len(cached)} members from an interrupted session.")
        if ask_yn("Resume from where you left off?", "y"):
            # Insert cached members into DB too
            for m in cached:
                db_insert(con, m)
        else:
            cached = []; clear_cache(); ok("Cache cleared — starting fresh.")

    # Load all known keys from DB to skip already-scraped members
    db_seen = db_get_seen_keys(con)
    if db_seen:
        info(f"Skipping {len(db_seen)} already-scraped members from the database")

    # ── Launch scraper browser with copied profile ──
    browser_path = cfg["browser_path"]
    debug_port   = cfg.get("debug_port", 9222)
    cdp_url      = f"http://localhost:{debug_port}"

    section("LAUNCHING SCRAPER BROWSER")
    info("Starting isolated Brave with your copied session...")
    info(f"Port: {debug_port}  |  Folder: {user_data_dir}")
    print()

    launch_cmd = [
        browser_path,
        f"--remote-debugging-port={debug_port}",
        f"--user-data-dir={user_data_dir}",
        "--profile-directory=Default",
        "--no-first-run",
        "--no-default-browser-check",
        "--discord.com",
    ]

    import subprocess
    try:
        subprocess.Popen(launch_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        info("Browser process started. Waiting for it to be ready...")
        await asyncio.sleep(4)
    except Exception as e:
        err(f"Could not launch browser: {e}")
        warn("Try launching it manually:")
        warn(f'"{browser_path}" --remote-debugging-port={debug_port} --user-data-dir="{user_data_dir}" --profile-directory=Default --no-first-run')
        input(c(BOLD, "  >>> Press ENTER once the browser is open: "))

    # ── Connect via CDP ──
    p = await async_playwright().start()

    browser = None
    for attempt in range(3):
        if attempt > 0:
            await asyncio.sleep(3)
            if attempt == 2:
                warn("Still can't connect. Is another process using this port?")
                new_port = ask("Try a different port (or ENTER to quit)", "")
                if not new_port or not new_port.isdigit():
                    await p.stop(); return
                debug_port = int(new_port)
                cdp_url = f"http://localhost:{debug_port}"

        try:
            browser = await p.chromium.connect_over_cdp(cdp_url)
            ok("Connected to scraper browser!")
            break
        except Exception:
            if attempt < 2:
                info(f"Not ready yet, retrying... ({attempt + 1}/3)")
            else:
                err("Could not connect to browser.")
                err(f"Make sure nothing else is using port {debug_port}.")
                await p.stop(); return

    if not browser:
        await p.stop(); return

    ctx_list = browser.contexts
    ctx  = ctx_list[0] if ctx_list else await browser.new_context()
    page = ctx.pages[0] if ctx.pages else await ctx.new_page()

    # ── Check login ──
    await asyncio.sleep(2)
    current_url = page.url
    if "login" in current_url or "discord.com" not in current_url:
        info("Navigating to Discord...")
        try:
            await page.goto("https://discord.com/channels/@me", wait_until="domcontentloaded")
            await asyncio.sleep(3)
        except: pass

    if "login" in page.url:
        warn("Session expired — Discord is asking you to log in again.")
        warn("Options:")
        warn("  1) Log in manually in the browser window that just opened")
        warn("  2) Close everything and choose 'Refresh cookies' next run (option 3 in the menu)")
        input(c(BOLD, "  >>> Press ENTER once you're logged in: "))
        await asyncio.sleep(2)

    # Navigate to target channel
    if target.get("channel_id"):
        url = f"https://discord.com/channels/{target.get('server_id', '@me')}/{target['channel_id']}"
        info("Navigating to target channel...")
        try:
            await page.goto(url, wait_until="domcontentloaded")
            await asyncio.sleep(4)
        except Exception as nav_err:
            warn(f"Auto-navigate failed ({nav_err}). Please go there manually.")

        info("Check the browser — confirm the right channel loaded.")
        info("Member list sidebar should be visible on the right.")
        input(c(BOLD, "  >>> Press ENTER when ready: "))
    else:
        print(c(YELLOW, """
  In the browser window, navigate to the Discord server + channel you want to scrape.
  Make sure the member list sidebar is visible on the right.
  (Click the people icon in the top-right if it's hidden)"""))
        input(c(BOLD, "\n  >>> Press ENTER when you're on the right channel: "))

    print()
    info("Checking member sidebar...")
    ok_sidebar = await ensure_member_sidebar(page)
    if ok_sidebar:
        ok("Member list is visible!")
    else:
        warn("Couldn't auto-detect member list — please open it manually (people icon, top right)")
        input(c(BOLD, "  >>> Press ENTER when member list is visible: "))

    await asyncio.sleep(1)

    # ── Scrape loop — keep going without restarting ──
    # Seed in-memory seen set from DB + cache so scraper skips known members
    all_seen_keys = set(db_seen)
    for m in cached:
        k = m.get("username") or m.get("display_name") or ""
        if k: all_seen_keys.add(k)

    # Pass seen keys into scrape so it can skip at the profile-open stage
    filters["_seen_keys"] = all_seen_keys

    while True:
        try:
            batch = await scrape(page, filters)
        except KeyboardInterrupt:
            print(c(YELLOW, "\n\n  Stopped! Saving cached progress..."))
            batch = load_cache()
            info(f"{len(batch)} members saved to cache. Run again to resume.")
            print(c(DIM, "\n  Browser left open — close it manually.\n"))
            con.close()
            return

        # Save new members into DB + update seen set
        new_count = 0
        for m in batch:
            k = m.get("username") or m.get("display_name") or ""
            if k and k not in all_seen_keys:
                all_seen_keys.add(k)
                db_insert(con, m)
                new_count += 1

        # Export full DB to HTML
        all_members = db_all_members(con)
        ts      = datetime.now().strftime("%Y%m%d_%H%M%S")
        out     = os.path.join(OUTPUT_DIR, f"discord_members_{ts}.html")
        abs_out = os.path.abspath(out)
        meta    = {
            "scraped_at": datetime.now(timezone.utc).isoformat(),
            "total": len(all_members),
            "filters": filters,
        }
        with open(out, "w", encoding="utf-8") as f:
            f.write(build_html(all_members, meta))

        clear_cache()

        section("RESULTS")
        ok(f"New this batch : {new_count}")
        ok(f"Total in DB    : {db_count(con)}")
        ok(f"Exported HTML  → {abs_out}")

        # Clickable file link — works in Windows Terminal and most modern terminals
        file_url = "file:///" + abs_out.replace("\\", "/")
        print()
        print(c(CYAN,  f"  ┌─ Open your results ──────────────────────────────────┐"))
        print(c(CYAN,  f"  │") + f"  \033]8;;{file_url}\033\\{c(BOLD + BLUE, abs_out)}\033]8;;\033\\" + c(CYAN, "  │"))
        print(c(CYAN,  f"  └──────────────────────────────────────────────────────┘"))
        print(c(DIM,   "  (Ctrl+click the path above to open, or copy-paste it into your browser)"))

        # Ask to scrape more
        print()
        print(c(BOLD,  "  What do you want to do next?"))
        print(c(DIM,   "  [1] Scrape more members from this same channel"))
        print(c(DIM,   "  [2] Switch to a different channel / server"))
        print(c(DIM,   "  [3] Change filters and scrape again"))
        print(c(DIM,   "  [4] Done — exit\n"))
        choice = ask("Choice", "4")

        if choice == "1":
            filters = prompt_filters()
            filters["_seen_keys"] = all_seen_keys
            continue

        elif choice == "2":
            target = prompt_target()
            filters = prompt_filters()
            filters["_seen_keys"] = all_seen_keys
            if target.get("channel_id"):
                url = f"https://discord.com/channels/{target.get('server_id', '@me')}/{target['channel_id']}"
                info("Navigating to new channel...")
                try:
                    await page.goto(url, wait_until="domcontentloaded")
                    await asyncio.sleep(4)
                except Exception as nav_err:
                    warn(f"Auto-navigate failed ({nav_err}). Please go there manually.")
                input(c(BOLD, "  >>> Press ENTER when ready: "))
            else:
                print(c(YELLOW, "\n  Navigate to the new channel in the browser window."))
                input(c(BOLD,   "  >>> Press ENTER when you're on the right channel: "))
            info("Checking member sidebar...")
            await ensure_member_sidebar(page)
            await asyncio.sleep(1)
            continue

        elif choice == "3":
            filters = prompt_filters()
            filters["_seen_keys"] = all_seen_keys
            continue

        else:
            break

    con.close()
    print(c(DIM, "\n  Browser left open — close it manually when done.\n"))
    # DO NOT call ctx.close() or p.stop() — browser stays open


if __name__ == "__main__":
    import sys
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print(c(YELLOW, "\n\n  Exited. Run again to resume from cache.\n"))
    finally:
        # Silence residual pipe/transport errors during interpreter shutdown
        if sys.platform == "win32":
            import os as _os
            _os.environ.setdefault("PYTHONWARNINGS", "ignore")
