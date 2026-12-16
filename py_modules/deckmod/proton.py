"""
SteamOS / Proton Integration:
1. Discovers all Steam libraries (internal SSD at ~/.local/share/Steam and
   MicroSD cards under /run/media/...) by parsing libraryfolders.vdf.
2. Locates each game's install folder and Proton prefix (compatdata/<appid>/pfx).
3. Automatically builds the WINEDLLOVERRIDES string and Script Extender wrappers
   to apply via SteamClient.Apps.SetAppLaunchOptions on the frontend.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable

from .games.registry import GameDefinition


VDF_PATH_RE = re.compile(r'"path"\s+"([^"]+)"')
ACF_FIELD_RE = re.compile(r'"(appid|name|installdir)"\s+"([^"]+)"')

NON_GAME_APP_PREFIXES = (
    "proton ",
    "steam linux runtime",
    "steamworks common redistributables",
    "steam controller",
)


def normalize_game_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", title.lower())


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
    nexus_title_to_domain: dict[str, str] | None = None,
) -> list[dict[str, object]]:
    libraries = discover_steam_libraries(steam_root)
    detected: list[dict[str, object]] = []
    seen_app_ids: set[int] = set()

    for lib in libraries:
        steamapps = lib / "steamapps"
        storage_medium = "microsd" if "/run/media" in str(lib) else "ssd"

        for app_id, game_def in registry.items():
            if app_id in seen_app_ids:
                continue
            manifest = steamapps / f"appmanifest_{app_id}.acf"
            install_dir = steamapps / "common" / game_def.steam_folder_name
            if manifest.exists() or install_dir.exists():
                seen_app_ids.add(app_id)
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
                        "storage_medium": storage_medium,
                        "profile_type": "verified",
                    }
                )

        # Also auto-discover any other installed Steam game via appmanifest_*.acf
        if nexus_title_to_domain and steamapps.is_dir():
            for acf_file in sorted(steamapps.glob("appmanifest_*.acf")):
                try:
                    raw_acf = acf_file.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                fields = {k: v for k, v in ACF_FIELD_RE.findall(raw_acf)}
                if "appid" not in fields or "name" not in fields or "installdir" not in fields:
                    continue
                try:
                    app_id = int(fields["appid"])
                except ValueError:
                    continue
                if app_id in seen_app_ids:
                    continue

                title_lower = fields["name"].strip().lower()
                if any(title_lower.startswith(prefix) for prefix in NON_GAME_APP_PREFIXES):
                    continue

                norm_title = normalize_game_title(fields["name"])
                matched_domain = nexus_title_to_domain.get(norm_title)
                if not matched_domain:
                    continue

                install_dir = steamapps / "common" / fields["installdir"]
                if not install_dir.exists():
                    continue

                seen_app_ids.add(app_id)
                compatdata = steamapps / "compatdata" / str(app_id) / "pfx"
                detected.append(
                    {
                        "app_id": app_id,
                        "nexus_domain": matched_domain,
                        "name": fields["name"],
                        "install_path": str(install_dir),
                        "mod_target_path": str(install_dir),
                        "compatdata_path": str(compatdata) if compatdata.exists() else None,
                        "storage_medium": storage_medium,
                        "profile_type": "auto",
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
    Builds Steam Launch Options by combining required WINEDLLOVERRIDES with any
    existing user parameters (e.g. mangohud) without duplication.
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
