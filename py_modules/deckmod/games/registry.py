"""
Declarative, modular registry of supported SteamOS games.
Additional games can be defined here or loaded dynamically from JSON files in
~/.config/deckmod/games/*.json without recompiling the plugin.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class GameDefinition:
    app_id: int
    nexus_domain: str
    name: str
    steam_folder_name: str
    # Subfolder where mods are deployed (e.g. "Data" for Skyrim, "" for Cyberpunk root)
    mod_root_relpath: str = ""
    # Uses LOOT / plugins.txt for .esp/.esm/.esl?
    uses_bethesda_load_order: bool = False
    # Uses CryEngine mods/<mod_folder>/mod.manifest + mods/mod_order.txt (KCD 1 & KCD 2)?
    uses_cryengine_mod_order: bool = False
    # Relative path inside compatdata/<appid>/pfx/drive_c/users/steamuser/
    plugins_txt_appdata_relpath: str | None = None
    # Automatic mapping of known DLLs -> WINEDLLOVERRIDES mode (e.g. "n,b")
    known_dll_overrides: dict[str, str] = field(default_factory=dict)
    # Alternative launcher executable if a Script Extender is installed in the game root
    script_extender_exe: str | None = None


BUILTIN_GAMES: dict[int, GameDefinition] = {
    489830: GameDefinition(
        app_id=489830,
        nexus_domain="skyrimspecialedition",
        name="The Elder Scrolls V: Skyrim Special Edition",
        steam_folder_name="Skyrim Special Edition",
        mod_root_relpath="Data",
        uses_bethesda_load_order=True,
        plugins_txt_appdata_relpath="AppData/Local/Skyrim Special Edition/plugins.txt",
        known_dll_overrides={"d3dx9_42": "n,b", "winhttp": "n,b"},
        script_extender_exe="skse64_loader.exe",
    ),
    377160: GameDefinition(
        app_id=377160,
        nexus_domain="fallout4",
        name="Fallout 4",
        steam_folder_name="Fallout 4",
        mod_root_relpath="Data",
        uses_bethesda_load_order=True,
        plugins_txt_appdata_relpath="AppData/Local/Fallout4/plugins.txt",
        known_dll_overrides={"winhttp": "n,b"},
        script_extender_exe="f4se_loader.exe",
    ),
    1091500: GameDefinition(
        app_id=1091500,
        nexus_domain="cyberpunk2077",
        name="Cyberpunk 2077",
        steam_folder_name="Cyberpunk 2077",
        mod_root_relpath="",
        known_dll_overrides={
            "version": "n,b",   # Cyber Engine Tweaks / RED4ext
            "winmm": "n,b",     # RED4ext / ArchiveXL / TweakXL
        },
    ),
    413150: GameDefinition(
        app_id=413150,
        nexus_domain="stardewvalley",
        name="Stardew Valley",
        steam_folder_name="Stardew Valley",
        mod_root_relpath="Mods",
        known_dll_overrides={},
        script_extender_exe="StardewModdingAPI.exe",
    ),
    1086940: GameDefinition(
        app_id=1086940,
        nexus_domain="baldursgate3",
        name="Baldur's Gate 3",
        steam_folder_name="Baldurs Gate 3",
        mod_root_relpath="Data",
        known_dll_overrides={
            "DWrite": "n,b",    # BG3 Script Extender (Norbyte)
        },
    ),
    292030: GameDefinition(
        app_id=292030,
        nexus_domain="witcher3",
        name="The Witcher 3: Wild Hunt",
        steam_folder_name="The Witcher 3",
        mod_root_relpath="mods",
        known_dll_overrides={"dinput8": "n,b"},
    ),
    1245620: GameDefinition(
        app_id=1245620,
        nexus_domain="eldenring",
        name="ELDEN RING",
        steam_folder_name="ELDEN RING/Game",
        mod_root_relpath="",
        known_dll_overrides={"dinput8": "n,b"},  # Elden Mod Loader / Seamless Co-op
    ),
    22380: GameDefinition(
        app_id=22380,
        nexus_domain="newvegas",
        name="Fallout: New Vegas",
        steam_folder_name="Fallout New Vegas",
        mod_root_relpath="Data",
        uses_bethesda_load_order=True,
        plugins_txt_appdata_relpath="AppData/Local/FalloutNV/plugins.txt",
        script_extender_exe="nvse_loader.exe",
    ),
    22330: GameDefinition(
        app_id=22330,
        nexus_domain="oblivion",
        name="The Elder Scrolls IV: Oblivion",
        steam_folder_name="Oblivion",
        mod_root_relpath="Data",
        uses_bethesda_load_order=True,
        plugins_txt_appdata_relpath="AppData/Local/Oblivion/plugins.txt",
    ),
    1716740: GameDefinition(
        app_id=1716740,
        nexus_domain="starfield",
        name="Starfield",
        steam_folder_name="Starfield",
        mod_root_relpath="Data",
        uses_bethesda_load_order=True,
        plugins_txt_appdata_relpath="AppData/Local/Starfield/plugins.txt",
        known_dll_overrides={"winhttp": "n,b"},
        script_extender_exe="sfse_loader.exe",
    ),
    582010: GameDefinition(
        app_id=582010,
        nexus_domain="monsterhunterworld",
        name="Monster Hunter: World",
        steam_folder_name="Monster Hunter World",
        mod_root_relpath="",
        known_dll_overrides={"dinput8": "n,b", "hid": "n,b"},
    ),
    1446780: GameDefinition(
        app_id=1446780,
        nexus_domain="monsterhunterrise",
        name="MONSTER HUNTER RISE",
        steam_folder_name="MonsterHunterRise",
        mod_root_relpath="",
        known_dll_overrides={"dinput8": "n,b"},
    ),
    2050650: GameDefinition(
        app_id=2050650,
        nexus_domain="residentevil42023",
        name="Resident Evil 4",
        steam_folder_name="RESIDENT EVIL 4  BIOHAZARD RE4",
        mod_root_relpath="",
        known_dll_overrides={"dinput8": "n,b"},
    ),
    883710: GameDefinition(
        app_id=883710,
        nexus_domain="residentevil22019",
        name="Resident Evil 2",
        steam_folder_name="RESIDENT EVIL 2  BIOHAZARD RE2",
        mod_root_relpath="",
        known_dll_overrides={"dinput8": "n,b"},
    ),
    1196590: GameDefinition(
        app_id=1196590,
        nexus_domain="residentevilvillage",
        name="Resident Evil Village",
        steam_folder_name="Resident Evil Village BIOHAZARD VILLAGE",
        mod_root_relpath="",
        known_dll_overrides={"dinput8": "n,b"},
    ),
    814380: GameDefinition(
        app_id=814380,
        nexus_domain="sekiro",
        name="Sekiro: Shadows Die Twice",
        steam_folder_name="Sekiro",
        mod_root_relpath="",
        known_dll_overrides={"dinput8": "n,b"},
    ),
    374320: GameDefinition(
        app_id=374320,
        nexus_domain="darksouls3",
        name="DARK SOULS III",
        steam_folder_name="DARK SOULS III/Game",
        mod_root_relpath="",
        known_dll_overrides={"dinput8": "n,b"},
    ),
    892970: GameDefinition(
        app_id=892970,
        nexus_domain="valheim",
        name="Valheim",
        steam_folder_name="Valheim",
        mod_root_relpath="",
        known_dll_overrides={"winhttp": "n,b"},  # BepInEx
    ),
    1966720: GameDefinition(
        app_id=1966720,
        nexus_domain="lethalcompany",
        name="Lethal Company",
        steam_folder_name="Lethal Company",
        mod_root_relpath="",
        known_dll_overrides={"winhttp": "n,b"},  # BepInEx
    ),
    367520: GameDefinition(
        app_id=367520,
        nexus_domain="hollowknight",
        name="Hollow Knight",
        steam_folder_name="Hollow Knight",
        mod_root_relpath="",
    ),
    264710: GameDefinition(
        app_id=264710,
        nexus_domain="subnautica",
        name="Subnautica",
        steam_folder_name="Subnautica",
        mod_root_relpath="",
        known_dll_overrides={"winhttp": "n,b"},  # BepInEx
    ),
    1145360: GameDefinition(
        app_id=1145360,
        nexus_domain="hades",
        name="Hades",
        steam_folder_name="Hades",
        mod_root_relpath="Content/Mods",
    ),
    990080: GameDefinition(
        app_id=990080,
        nexus_domain="hogwartslegacy",
        name="Hogwarts Legacy",
        steam_folder_name="Hogwarts Legacy",
        mod_root_relpath="Phoenix/Content/Paks/~mods",
    ),
    1623730: GameDefinition(
        app_id=1623730,
        nexus_domain="palworld",
        name="Palworld",
        steam_folder_name="Palworld",
        mod_root_relpath="Pal/Content/Paks/~mods",
        known_dll_overrides={"dwmapi": "n,b"},
    ),
    1174180: GameDefinition(
        app_id=1174180,
        nexus_domain="reddeadredemption2",
        name="Red Dead Redemption 2",
        steam_folder_name="Red Dead Redemption 2",
        mod_root_relpath="",
        known_dll_overrides={"dinput8": "n,b", "version": "n,b"},
    ),
    275850: GameDefinition(
        app_id=275850,
        nexus_domain="nomanssky",
        name="No Man's Sky",
        steam_folder_name="No Man's Sky",
        mod_root_relpath="GAMEDATA/PCBANKS/MODS",
    ),
    379430: GameDefinition(
        app_id=379430,
        nexus_domain="kingdomcomedeliverance",
        name="Kingdom Come: Deliverance",
        steam_folder_name="KingdomComeDeliverance",
        mod_root_relpath="mods",  # Strictly lowercase on Linux/SteamOS!
        uses_cryengine_mod_order=True,
    ),
    1771300: GameDefinition(
        app_id=1771300,
        nexus_domain="kingdomcomedeliverance2",
        name="Kingdom Come: Deliverance II",
        steam_folder_name="KingdomComeDeliverance2",
        mod_root_relpath="mods",  # Strictly lowercase on Linux/SteamOS!
        uses_cryengine_mod_order=True,
    ),
    294100: GameDefinition(
        app_id=294100,
        nexus_domain="rimworld",
        name="RimWorld",
        steam_folder_name="RimWorld",
        mod_root_relpath="Mods",
    ),
    105600: GameDefinition(
        app_id=105600,
        nexus_domain="terraria",
        name="Terraria",
        steam_folder_name="Terraria",
        mod_root_relpath="",
    ),
}


def load_game_registry(custom_dir: Path | None = None) -> dict[int, GameDefinition]:
    registry = dict(BUILTIN_GAMES)
    if custom_dir and custom_dir.exists():
        for json_file in sorted(custom_dir.glob("*.json")):
            raw = json.loads(json_file.read_text(encoding="utf-8"))
            game = GameDefinition(**raw)
            registry[game.app_id] = game
    return registry
