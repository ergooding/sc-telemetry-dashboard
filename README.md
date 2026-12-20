# Star Citizen telemetry dashboard (unofficial)

A local dashboard for the game's telemetry service: live ship/pilot status, a context-aware layout, a hangar log and
weapon loadout planner, and station shop prices. Everything runs on your own computer; telemetry never leaves it.

Unofficial fan tool. Not affiliated with or endorsed by Cloud Imperium Games, UEX or the Star Citizen Wiki.

## Set up

1. Install Python 3.12 or newer.
2. In this folder:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```
3. Generate the telemetry protocol stubs (`gen/`) from a clone of the
   [Star Citizen SDK](https://github.com/cig-oss/starcitizen-sdk). They are not included in this repository:
   ```powershell
   git clone https://github.com/cig-oss/starcitizen-sdk
   .\gen_proto.ps1 -Sdk .\starcitizen-sdk
   ```
4. Start it and open <http://127.0.0.1:8650/>:
   ```powershell
   .\run.ps1
   ```
5. Open the **Settings** tab (it opens by itself on first run):
   - **Game telemetry:** enable the telemetry service in the game (Options → Comms) and paste its passphrase.
   - **UEX shop prices (optional):** create a free account at [uexcorp.space](https://uexcorp.space), create an *app*
     (API → My Apps) and paste the app's **Bearer token**.
   - Tick *Remember on this computer* to keep them. On Windows they are encrypted with your login (DPAPI).

## Good citizenship

- **Controls** (the buttons that press in-game actions) only send one documented action per click, never
  automatically, and are disarmed until you arm them. Telemetry never triggers an action.
- The Star Citizen Wiki API and UEX are free, community-run services. This tool caches everything on disk and
  rate-limits itself. Please consider supporting them (links in the page footer).
- UEX prices are community reports and may be stale or wrong. Wiki ship data can lag the current game build.

## Licence

The code here is MIT (see `LICENSE`). Using it with the game means accepting the Star Citizen Developer Terms and
Licence from the SDK: free, non-commercial, Star Citizen only. The Wiki API and UEX have their own terms.

## Files

- `gen_proto.ps1` — generates `gen/` from the SDK. `collector.py` — telemetry client + local web server. `run.ps1` — launcher (`-Prompt` asks for credentials in
  the terminal instead; `-Capture` records raw frames).
- `dashboard.html`, `widgets.js`, `theme.css` — the page. Edits show up on refresh.
- `wiki_cache.py`, `uex_cache.py`, `hangar.py`, `settings.py` — caches, local logs and saved credentials.
- `data/` (events, hangar log, loadouts), `cache/` (wiki and UEX responses), `config/` (saved credentials) are
  created locally. **Do not share `config/` or `data/`.**
