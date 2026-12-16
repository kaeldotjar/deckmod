"""
Integracao SteamOS / Proton:
1. Descobre todas as bibliotecas Steam (SSD interno em ~/.local/share/Steam e
   cartoes MicroSD em /run/media/...) lendo libraryfolders.vdf.
2. Localiza a pasta do jogo e seu prefixo Proton (compatdata/<appid>/pfx).
3. Monta automaticamente a string WINEDLLOVERRIDES e redirecionamento de Script
   Extenders para aplicar via SteamClient.Apps.SetAppLaunchOptions no frontend.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable

from .games.registry import GameDefinition


VDF_PATH_RE = re.compile(r'"path"\s+"([^"]+)"')


def discover_steam_libraries(steam_root: Path | None = None) -> list[Path]:
    if steam_root is None:
        steam_root = Path.home() / ".local" / "share" / "Steam"

    libraries: list[Path] = []
    if steam_root.exists():
        libraries.append(steam_root)

    vdf_file = steam_root / "steamapps" / "libraryfolders.vdf"
    if vdf_file.exists():
        content = vdf_file.read_text(encoding="utf-8", errors="ignore")
        for raw_path in VDF_PATH_RE.findall(content):
            lib_path = Path(raw_path.replace("\\\\", "/"))
            if lib_path.exists() and lib_path not in libraries:
                libraries.append(lib_path)

    return libraries


def detect_installed_games(
    registry: dict[int, GameDefinition],
    steam_root: Path | None = None,
) -> list[dict[str, object]]:
    libraries = discover_steam_libraries(steam_root)
    detected: list[dict[str, object]] = []

    for lib in libraries:
        steamapps = lib / "steamapps"
        for app_id, game_def in registry.items():
            manifest = steamapps / f"appmanifest_{app_id}.acf"
            install_dir = steamapps / "common" / game_def.steam_folder_name
            if manifest.exists() or install_dir.exists():
                compatdata = steamapps / "compatdata" / str(app_id) / "pfx"
                detected.append(
                    {
                        "app_id": app_id,
                        "nexus_domain": game_def.nexus_domain,
                        "name": game_def.name,
                        "install_path": str(install_dir),
                        "mod_target_path": str(
                            install_dir / game_def.mod_root_relpath
                            if game_def.mod_root_relpath
                            else install_dir
                        ),
                        "compatdata_path": str(compatdata) if compatdata.exists() else None,
                        "storage_medium": "microsd" if "/run/media" in str(lib) else "ssd",
                    }
                )
    return detected


def build_proton_launch_options(
    original_options: str,
    game_def: GameDefinition,
    active_dlls: Iterable[str],
    game_install_path: Path,
) -> str:
    """
    Gera as Opcoes de Inicializacao do Steam combinando WINEDLLOVERRIDES necessarios
    com qualquer parametro que o usuario ja usava (ex: mangohud), sem duplicar.
    """
    overrides: list[str] = []
    for dll_name in active_dlls:
        mode = game_def.known_dll_overrides.get(dll_name, "n,b")
        overrides.append(f"{dll_name}={mode}")

    cleaned = re.sub(r'WINEDLLOVERRIDES="[^"]*"\s*', "", original_options).strip()
    prefix_parts: list[str] = []

    if overrides:
        joined = ";".join(overrides)
        prefix_parts.append(f'WINEDLLOVERRIDES="{joined}"')

    if not prefix_parts:
        return cleaned

    prefix_str = " ".join(prefix_parts)
    if "%command%" in cleaned:
        return f"{prefix_str} {cleaned}".strip()
    if cleaned:
        return f"{prefix_str} {cleaned} %command%".strip()
    return f"{prefix_str} %command%"
