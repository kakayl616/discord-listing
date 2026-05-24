# Discord Member Scraper v4

Scrapes Discord member profiles and exports a clean HTML file.
Click any username in the HTML to copy it to your clipboard.

---

## FIRST TIME SETUP — Read this before anything else

### Step 1 — Install Python

1. Go to **https://www.python.org/downloads/**
2. Click the big yellow **Download Python** button
3. Run the installer
4. **IMPORTANT:** On the very first screen of the installer, check the box that says **"Add Python to PATH"** before clicking anything else
5. Click **Install Now** and wait for it to finish

To confirm it worked, open **PowerShell** (press the Windows key, type `powershell`, press Enter) and type:

```
python --version
```

You should see something like `Python 3.x.x`. If you see an error, reinstall Python and make sure to check the PATH box.

---

### Step 2 — Install the required packages

Open **PowerShell** and run these two commands **one at a time**.
Copy the first one, paste it, press Enter, wait for it to finish — then do the second one.

```
pip install playwright python-dateutil
```

```
playwright install chromium
```

You'll see a lot of text scrolling — that's normal. Wait until it's done before moving on.

---

### Step 3 — Run the scraper

1. Put the `scraper.py` file somewhere easy to find, like your Desktop or a folder called `Discord Scraper`
2. Open **PowerShell**
3. Navigate to where `scraper.py` is. Type `cd ` followed by the folder path. For example:

```
cd C:\Users\YourName\Desktop
```

> Replace `YourName` with your actual Windows username. If you're not sure, open File Explorer and look at the address bar when you're in your Desktop folder.

4. Run the scraper:

```
python scraper.py
```

---

### Step 4 — First run setup wizard

The first time you run it, the scraper will ask you four things:

**1. Browser executable path**
This is where `brave.exe` is on your computer. The default is almost always correct — just press Enter unless you installed Brave somewhere unusual.

**2. Your existing browser profile path**
This is the folder that contains your Discord login cookies. The scraper will **copy** this profile — so you don't need to log in again in the scraper browser.

To find your profile path:
- Open Brave
- In the address bar, type `brave://version` and press Enter
- Look for the line that says **Profile Path**
- Copy that full path (it looks like `C:\Users\YourName\AppData\Local\BraveSoftware\Brave-Browser\User Data\Profile 1`)

**3. Scraper folder path**
This is where the scraper's isolated browser will live. The default `C:\BraveScraper\S1` is fine. You don't need to create this folder — the scraper creates it automatically.

**4. Debug port**
Leave this as `9222` unless you're running multiple scrapers at the same time (see the multi-profile section below).

After setup, the scraper will ask you to **close all Brave windows** so it can safely copy your profile. Once copied, it launches its own separate Brave browser automatically — already logged in.

---

### Step 5 — Open your results

The HTML file is saved in the `output` folder (created automatically next to `scraper.py`).
Open it in any browser. Click a username to copy it to your clipboard.

---

## How the session works

- The scraper **copies** your existing Brave profile (with all your Discord cookies) into a separate folder
- It launches that copy as a completely isolated Brave instance
- Your main Brave is **not touched at all** — you can use it normally while the scraper runs
- The scraper browser and your main browser run side by side with zero interference

**Session expired?** If Discord asks you to log in again in the scraper browser, choose option `3 — Refresh cookies` from the menu on the next run. It will re-copy your cookies from your main profile (make sure you're still logged in there).

---

## Running multiple scrapers at the same time

Want to scrape multiple Discord servers simultaneously using different accounts?

Run the scraper multiple times (in separate PowerShell windows). When it asks during setup, give each one a different folder and port:

| Scraper | Folder | Port |
|---|---|---|
| Scraper 1 | `C:\BraveScraper\S1` | `9222` |
| Scraper 2 | `C:\BraveScraper\S2` | `9223` |
| Scraper 3 | `C:\BraveScraper\S3` | `9224` |

Each one copies a different source profile (different Discord account) and runs on its own port. They don't interfere with each other or your main browser.

---

## Filters

When the scraper asks for filters:

- **Nitro only** — only collect members with Nitro (any tier)
- **Steam only** — only collect members with Steam connected
- **Both enabled** — collects members with Nitro **OR** Steam (either one is fine)
- **Date filters** — filter by Discord account creation date

---

## What gets tracked for Nitro

- Whether the member has Nitro ✓
- Nitro tier (Basic, Classic, Platinum) — when Discord shows it ✓
- Subscriber since date (when they first subscribed) — when Discord shows it ✓

All of this shows up in the exported HTML.

---

## Troubleshooting

**"python is not recognized"**
→ You didn't check "Add Python to PATH" during install. Uninstall Python, reinstall it, and check that box.

**"Could not copy profile — Permission denied"**
→ Brave is still running in the background. Open Task Manager (Ctrl+Shift+Esc), find any `brave.exe` process, right-click → End Task. Then try again.

**"Could not connect to browser"**
→ The scraper will retry automatically. If it keeps failing, another app might be using that port. Try changing the debug port to `9223` in the settings (delete `data/config.json` to redo setup).

**Session expired / Discord asking to log in**
→ Run the scraper again and choose option `3 — Refresh cookies` from the menu. Make sure you're still logged into Discord in your main Brave first.

**Scraper not finding members**
→ Make sure the member list sidebar is open on the right side in Discord
→ Click the people icon in the top-right corner of the channel to show it

**HTML username shows display name instead of username**
→ Discord sometimes hides the real username. If the scraper only found the display name, that's what got stored.

**NotImplementedError on Windows**
→ Make sure you're using the latest version of `scraper.py`

---

## Files

```
scraper.py        — the main script
data/config.json  — your saved settings (auto-created, delete to redo setup)
data/cache.json   — progress saved every 10 members (auto-deleted on finish)
output/           — HTML exports go here
```
