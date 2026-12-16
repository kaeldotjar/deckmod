"""
Registro declarativo e modular de jogos suportados no SteamOS.
Novos jogos podem ser adicionados aqui ou carregados de arquivos JSON em
~/.config/deckmod/games/*.json sem recompilar o plugin.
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
    # Subpasta onde os mods sao injetados (ex: "Data" no Skyrim, "" na raiz do Cyberpunk)
    mod_root_relpath: str = ""
    # Usa LOOT / plugins.txt para .esp/.esm/.esl?
    uses_bethesda_load_order: bool = False
    # Caminho relativo dentro de compatdata/<appid>/pfx/drive_c/users/steamuser/
    plugins_txt_appdata_relpath: str | None = None
    # Mapeamento automatico de DLLs conhecidas -> modo WINEDLLOVERRIDES (ex: "n,b")
    known_dll_overrides: dict[str, str] = field(default_factory=dict)
    # Executavel alternativo caso um Script Extender esteja presente na raiz do jogo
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
}


def load_game_registry(custom_dir: Path | None = None) -> dict[int, GameDefinition]:
    registry = dict(BUILTIN_GAMES)
    if custom_dir and custom_dir.exists():
        for json_file in sorted(custom_dir.glob("*.json")):
            raw = json.loads(json_file.read_text(encoding="utf-8"))
            game = GameDefinition(**raw)
            registry[game.app_id] = game
    return registry
