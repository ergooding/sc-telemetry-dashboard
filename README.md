# Star Citizen Telemetry Dashboard (unofficial)

A live dashboard for your Star Citizen game: ship status, weapons, quantum travel, loadout planner and shop prices.
It runs only on your own PC.

![Flight](docs/flight.png)

## Install (about 5 minutes, no coding)

1. **Install Python** from [python.org/downloads](https://www.python.org/downloads/). On the first screen, tick **"Add python.exe to PATH"**.
2. **Download this project:** green **Code** button, then **Download ZIP**. Unzip it anywhere.
3. **Double-click `setup.bat`** and wait until it says "All set".
4. **Double-click `start.bat`.** Your browser opens the dashboard.
5. In the dashboard, open **Settings**. In the game go to **Options → Comms**, switch on the telemetry service, and paste its passphrase. Click **Save & connect**.

Next time, just double-click `start.bat` while the game is running.

*Optional, for shop prices:* make a free account at [uexcorp.space](https://uexcorp.space), create an **app** (API → My Apps), and paste the app's **Bearer token** in Settings.

## What you get

| | |
|---|---|
| ![Flight](docs/flight.png) **Flight**: speed, shields, fuel, quantum travel with a speed curve, weapons (hover for stats), power, contract. | ![Hangar](docs/hangar.png) **Hangar**: a ship's firepower, defence, power and travel, each with the parts behind it. |
| ![Loadout planner](docs/planner.png) **Loadout planner**: every part in one table. Mark what you have fitted, plan what you want next. | ![Target picker](docs/target.png) **Compare against any ship**: see which of your guns get through its armour. |
| ![Shops](docs/shops.png) **Shops**: station shop prices, for your location or any other. | ![Pilot](docs/pilot.png) **Pilot**: health, oxygen and the environment around you. |
| ![Controls](docs/controls.png) **Controls**: optional buttons that press in-game actions, one click at a time. | ![MIDI](docs/midi.png) **MIDI**: point foot pedals or pads straight at game actions, without keybinds. |
| ![Settings](docs/settings.png) **Settings**: your passphrase and token. They stay on your PC. | |

The dashboard follows what you're doing and switches tab for you. You can turn that off at the top. Shop lists are tables whose columns fit the category (size, class, grade and performance for ship parts; weight, protection and temperature range for armour; damage and magazine for personal weapons), with sorting, filters and pages. Changing a part in the Hangar opens a picker that searches everything that fits, compares it with what is fitted and shows the effect on the whole ship. The game only reports guns, so mark swapped power plants, shields, coolers, drives and radars as fitted yourself; that and your plans are saved per ship. Parts you plan for a ship become a shopping plan: fewest stops, cheapest, or staying in your system, with the total set against your balance. A preflight card on the Flight tab lists only what needs attention before you leave. Click a part, item or weapon and its details open in the panel on the right. Prefer the previous layout? Add `?layout=1` to the address (`?layout=2` switches back).

## MIDI pedals, pads and joysticks

**Controls → MIDI**: choose your device, click **Add a control**, press the pedal and pick what it does. Nothing is mapped until you map it.

- **Game action**: pressed directly in the game, no keybind needed. One press sends one action, only while controls are armed. Risky ones such as eject need a second press.
- **vJoy button or axis**: for what the game's action list lacks, such as throttle-style pedals, weapons and autoland. Needs the [vJoy](https://github.com/jshafer817/vJoy) driver and a binding in the game. It acts as a real joystick, so arming does not affect it.
- Coming from *SC MIDI Translator*? **Copy from SC MIDI Translator** reads its `translation_config.json`; the mappings stay on vJoy. Close the old app first: Windows gives a MIDI device to one program at a time.

**Controls → Joysticks**: save the order your joysticks should have and get a warning when the game renumbers them, make a repaired copy of an exported layout, and see what every button does.
For pictures of VKB Gladiator EVO sticks, put the keymap images in `stickmaps/` as `evo_omni.jpg` and `evo_std.jpg`; they are VKB's artwork, so they are not included.

## No game running? Try demo mode

Start the collector with `--capture` while you play and it records your session. Later, open **Settings → Demo mode**
(or start with `--demo`) to replay a recording as if it were live. Your player name and balance are replaced, nothing is
sent to the game, and your hangar log is left alone.

## Good to know

- **Unofficial fan tool.** Not affiliated with CIG, UEX or the Star Citizen Wiki.
- Everything stays on your PC. Nothing you do in the game is sent anywhere.
- Controls only press one documented game action per click or MIDI press, never automatically, and are switched off until you arm them.
- The game's own files are left alone. The one file this tool can add to the game folder is a repaired copy of a layout, when you ask for it.
- Shop prices come from [UEX](https://uexcorp.space) and ship and weapon stats from the [Star Citizen Wiki](https://api.star-citizen.wiki). Both are free and community-run, so this tool caches everything and asks gently. Please support them: [UEX on Patreon](https://www.patreon.com/uexcorp/membership), [Star Citizen Wiki on Ko-fi](https://ko-fi.com/starcitizentools).
- Prices are reported by players and can be out of date. Wiki stats can lag behind the game version; the Hangar warns you when they do.
- Streaming or sharing a screenshot? Add `?privacy=1` to the address to blur your name and balance.
- The game's telemetry doesn't report ammo or heat, so gun tiles show ready / not ready only.

## Licence

The code here is MIT (see `LICENSE`). Using it with the game means accepting the Star Citizen Developer Terms and
Licence from the [SDK](https://github.com/cig-oss/starcitizen-sdk): free, non-commercial, Star Citizen only.
`setup.bat` downloads the SDK's protocol files straight from CIG; they are not included in this repository.

## For developers

`collector.py` (Python, gRPC) serves `dashboard.html`, `controls.js`, `widgets.js` and `theme.css` on 127.0.0.1:8650; edits to those
show on refresh. Tests: `python -m unittest discover tests`. `run.ps1 -Prompt` asks for credentials in the terminal instead of the Settings tab.
`gen_proto.ps1 -Sdk <path>` regenerates `gen/` from a local SDK clone. Runtime folders `config/`, `data/` and
`cache/` are created locally and are git-ignored: do not share them.
