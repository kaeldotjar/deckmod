# DeckMod — SteamOS Mod Manager for Decky Loader

A native **SteamOS / Steam Deck** mod manager inspired by Vortex and Mod Organizer 2, built to run directly inside **Steam Gaming Mode** via **Decky Loader** — with first-class support for **Free Nexus Mods Accounts**.

## Key Features

- **Hybrid Gaming Mode UI (Controller-First):**
  - **Quick Access Sidebar (`...` button):** Instant **Vanilla / Safe Online Mode** switch, active download counter, quick mod toggles, and one-tap shortcut to the fullscreen manager.
  - **Fullscreen Steam Route (`/deckmod-manager`):** Guided download queue, Nexus Collections loader, D-Pad mod priority list, 1-click LOOT load order sorting, and interactive controller FOMOD wizard.
- **Free Nexus Mods Account Support (100% ToS Compliant):**
  - Pausable guided download queue that opens the official *"Slow Download"* page directly in Steam's built-in browser (`?tab=files&file_id=X&nmm=1`).
  - Automatic user-space `nxm://` protocol handler registered via `xdg-mime` (`~/.local/share/applications/deckmod-nxm.desktop`) — requires **no `root` access** and survives immutable SteamOS A/B system updates.
- **Local Wi-Fi QR Code Login:**
  - Authenticate your free Nexus Mods account from your smartphone by scanning an offline-generated SVG QR Code with a 4-digit confirmation PIN — no need to type a 64-character Personal API Key on the Steam Deck virtual keyboard.
- **Smart Same-Partition Hardlinks (SSD + MicroSD) & Case-Folding:**
  - Automatically places each game's staging directory on the same partition (`steamapps/deckmod_staging/<appid>`) for zero-overhead hardlinks across internal NVMe SSDs and MicroSD cards.
  - Normalizes Windows case-insensitive paths (`Data/Textures` vs. `data/textures`) against existing game files on Linux `ext4`/`btrfs` partitions.
- **Steam Deck Economy Mode:**
  - Verifies and stores the archive `SHA-256` hash in SQLite, extracts via bundled static `7zz`, and deletes the original `.zip`/`.7z`/`.rar` archive immediately after extraction to save up to 50% disk space.
- **Controller FOMOD Wizard & Bethesda Load Order (LOOT / TES4):**
  - Step-by-step controller UI for `fomod/ModuleConfig.xml` installers with option badges and embedded preview images.
  - 1-click plugin sorting (`.esm` / `.esl` / `.esp`) powered by `libloot` or the built-in binary `TES4` header & `MAST` topological sorter, writing `plugins.txt` and `loadorder.txt` directly into the game's Proton prefix (`compatdata`).
- **Real-Time Proton Automation (`WINEDLLOVERRIDES`):**
  - Detects modded DLL loaders (e.g., *Cyber Engine Tweaks*, *RED4ext*, *BG3 Script Extender*, *Elden Mod Loader*) and updates Steam Launch Options in real time via `SteamClient.Apps.SetAppLaunchOptions` without restarting Steam.

## Built-In Game Profiles

Out-of-the-box declarative profiles (extensible via JSON in `~/.config/deckmod/games/*.json`):

- *The Elder Scrolls V: Skyrim Special Edition* (`489830`)
- *Fallout 4* (`377160`)
- *Cyberpunk 2077* (`1091500`)
- *Stardew Valley* (`413150`)
- *Baldur's Gate 3* (`1086940`)
- *The Witcher 3: Wild Hunt* (`292030`)
- *ELDEN RING* (`1245620`)

## Installation on Steam Deck

1. Download or build `DeckMod-v0.2.3.zip`.
2. On your Steam Deck in **Gaming Mode**, press the **`...`** button and open **Decky Loader Settings** (gear icon).
3. Go to **General** -> enable **Developer Mode**.
4. Open the **Developer** tab -> select **Install Plugin from ZIP** and choose `DeckMod-v0.2.3.zip`.

## Building from Source

```bash
# 1. Run backend unit tests
python -m unittest discover -s tests -v

# 2. Install frontend dependencies and build Rollup bundle
npm install
npm run build

# 3. Bundle static Linux x86_64 7zz and package Decky ZIP (preserves Unix 0755 permissions)
python scripts/package_decky_zip.py --download-7zz
```

The installable archive will be generated at `out/DeckMod-v0.2.3.zip`.

## Project Structure

- `plugin.json` / `package.json` / `rollup.config.js`: Decky Loader manifest and build config.
- `main.py`: Async Python RPC backend entrypoint for Decky Loader.
- `scripts/nxm_handler.py`: IPC client invoked by `xdg-open` upon capturing `nxm://` links.
- `scripts/package_decky_zip.py`: Cross-platform Decky `.zip` bundler with Unix executable mode preservation and static `7zz` downloader.
- `py_modules/deckmod/`:
  - `db.py`: Transactional SQLite persistence (games, profiles, hardlinks, guided download queue).
  - `deployer.py`: Same-partition hardlink engine, Proton case-folding, and Vanilla rollback.
  - `fomod.py`: Case-insensitive `ModuleConfig.xml` parser and installer.
  - `loot_sorter.py`: `libloot` adapter + offline binary `TES4` header & `MAST` topological sorter.
  - `nxm_ipc.py`: Rootless `xdg-mime` protocol registration and Unix Domain Socket server.
  - `proton.py`: `libraryfolders.vdf` scanner (SSD + MicroSD) and `WINEDLLOVERRIDES` builder.
  - `qr_svg.py` & `qr_auth.py`: Zero-dependency SVG QR Code encoder and temporary LAN pairing HTTP server.
  - `games/registry.py`: Declarative game definitions.
  - `providers/`: Multi-source `ModProvider` interface (`base.py` + `nexus.py`).
- `src/`: React/TypeScript Gaming Mode UI (`@decky/ui` and `@decky/api`).
- `tests/`: Automated Python unit test suite.
