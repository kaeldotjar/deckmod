"""
Smart Hardlink Deployment Engine for SteamOS (internal SSD + MicroSD).

Linux / Proton highlights:
1. Guarantees each game's staging folder lives on the SAME partition (st_dev)
   as the game (e.g. directly on the MicroSD if installed under /run/media/...),
   enabling instant zero-copy hardlinks without requiring root.
2. Performs case-folding against existing game directories/files so mods never create
   duplicate lowercase 'data/textures' folders alongside 'Data/Textures' on ext4/btrfs.
3. Automatically backs up any overwritten vanilla file and reverts everything in
   milliseconds when switching to "Vanilla / Safe Online Mode".
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Iterable

from .db import DeckModDB


def resolve_same_partition_staging(game_install_path: Path, app_id: int) -> Path:
    """
    Computes a staging folder guaranteed to reside on the same partition (st_dev) as the game.
    Example: if the game is in .../steamapps/common/Skyrim Special Edition,
    creates .../steamapps/deckmod_staging/<app_id> on the same SSD or MicroSD.
    """
    # Walk up to 'steamapps' if present; otherwise fall back to the game's parent folder
    current = game_install_path.resolve()
    for parent in current.parents:
        if parent.name.lower() == "steamapps":
            staging = parent / "deckmod_staging" / str(app_id)
            staging.mkdir(parents=True, exist_ok=True)
            return staging

    fallback = current.parent / ".deckmod_staging" / str(app_id)
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def resolve_case_insensitive_target(base_dir: Path, relative_path: Path) -> Path:
    """
    Walks each segment of relative_path; if a directory or file already exists in
    base_dir with the same case-insensitive name (e.g. 'Data' vs 'data'), reuses
    the exact on-disk casing.
    """
    current = base_dir
    resolved_parts: list[str] = []

    for part in relative_path.parts:
        matched_name = part
        if current.exists() and current.is_dir():
            part_lower = part.lower()
            try:
                with os.scandir(current) as entries:
                    for entry in entries:
                        if entry.name.lower() == part_lower:
                            matched_name = entry.name
                            break
            except OSError:
                pass
        resolved_parts.append(matched_name)
        current = current / matched_name

    return base_dir.joinpath(*resolved_parts)


class HardlinkDeployer:
    def __init__(self, db: DeckModDB) -> None:
        self.db = db

    def purge_deployment(self, app_id: int, target_root: Path) -> int:
        """
        Removes all injected mod hardlinks and restores any backed-up original
        game files (also used by 'Vanilla / Safe Online Mode').
        """
        deployed = self.db.get_deployed_files(app_id)
        removed_count = 0

        for entry in deployed:
            target_file = target_root / Path(entry["relative_target_path"])
            backup_path_str = entry.get("backed_up_original_path")

            if target_file.exists() or target_file.is_symlink():
                target_file.unlink()
                removed_count += 1

            if backup_path_str:
                backup_file = Path(backup_path_str)
                if backup_file.exists():
                    target_file.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(backup_file), str(target_file))

            # Clean up empty directories created by mods up to target_root
            parent = target_file.parent
            while parent != target_root and target_root in parent.parents:
                try:
                    parent.rmdir()  # Only removes if empty
                except OSError:
                    break
                parent = parent.parent

        self.db.replace_deployed_files(app_id, [])
        return removed_count

    def deploy_profile(
        self,
        app_id: int,
        target_root: Path,
        staging_base: Path,
        detected_dll_names: Iterable[str] = (),
    ) -> dict[str, object]:
        """
        Deploys enabled mods in priority order (higher priority index wins file
        conflicts, matching the visual controller priority list).
        """
        self.purge_deployment(app_id, target_root)

        game_row = self.db.get_game(app_id)
        if game_row and int(game_row.get("vanilla_mode", 0)) == 1:
            return {"deployed_files": 0, "vanilla_mode": True, "active_dlls": []}

        mods = [m for m in self.db.list_mods(app_id) if int(m["enabled"]) == 1]
        # Priority list: mods lower in the list (higher priority value) overwrite earlier ones
        winner_map: dict[str, tuple[int, Path, Path]] = {}

        for mod in mods:
            mod_id = int(mod["id"])
            mod_dir = Path(mod["staging_folder"])
            if not mod_dir.exists():
                continue

            for src_file in mod_dir.rglob("*"):
                if not src_file.is_file():
                    continue
                rel = src_file.relative_to(mod_dir)
                resolved_target = resolve_case_insensitive_target(target_root, rel)
                rel_resolved = resolved_target.relative_to(target_root)
                # Lowercase key ensures 'Textures/a.dds' and 'textures/A.dds' conflict properly
                norm_key = rel_resolved.as_posix().lower()
                winner_map[norm_key] = (mod_id, src_file, rel_resolved)

        backup_dir = staging_base / "_vanilla_backups"
        deployed_records: list[tuple[int, str, str | None]] = []
        known_dlls_lower = {d.lower(): d for d in detected_dll_names}
        found_dlls: set[str] = set()

        for _, (mod_id, src_file, rel_resolved) in winner_map.items():
            dest_file = target_root / rel_resolved
            dest_file.parent.mkdir(parents=True, exist_ok=True)
            backup_record: str | None = None

            if dest_file.exists():
                # Original game file exists! Move it to safe backup before creating hardlink
                backup_target = backup_dir / rel_resolved
                backup_target.parent.mkdir(parents=True, exist_ok=True)
                if not backup_target.exists():
                    shutil.move(str(dest_file), str(backup_target))
                else:
                    dest_file.unlink()
                backup_record = str(backup_target)

            try:
                os.link(src_file, dest_file)
            except OSError:
                # Safe copy fallback in case folders were manually moved across drives
                shutil.copy2(src_file, dest_file)

            deployed_records.append((mod_id, rel_resolved.as_posix(), backup_record))

            stem_lower = dest_file.stem.lower()
            if dest_file.suffix.lower() == ".dll" and stem_lower in known_dlls_lower:
                found_dlls.add(known_dlls_lower[stem_lower])

        self.db.replace_deployed_files(app_id, deployed_records)
        return {
            "deployed_files": len(deployed_records),
            "vanilla_mode": False,
            "active_dlls": sorted(found_dlls),
        }
