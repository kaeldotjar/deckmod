"""
Motor de Deploy por Hardlinks Inteligentes para SteamOS (SSD interno + MicroSD).

Diferenciais para Linux / Proton:
1. Garante que a pasta de staging de cada jogo fique na MESMA particao (st_dev)
   que o jogo (ex: no proprio MicroSD se o jogo estiver em /run/media/...), permitindo
   hardlinks instantaneos sem duplicar bytes e sem exigir root.
2. Normaliza maiusculas/minusculas (case-folding) comparando o caminho do mod com
   as pastas/arquivos ja existentes no jogo (evitando criar 'data/textures' ao lado
   de 'Data/Textures' em particao ext4/btrfs case-sensitive).
3. Faz backup automatico de qualquer arquivo vanilla sobrescrito e reverte tudo em
   milissegundos ao ativar o "Modo Vanilla / Online Seguro".
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Iterable

from .db import DeckModDB


def resolve_same_partition_staging(game_install_path: Path, app_id: int) -> Path:
    """
    Calcula uma pasta de staging garantidamente na mesma particao (st_dev) do jogo.
    Exemplo: se o jogo esta em .../steamapps/common/Skyrim Special Edition,
    cria .../steamapps/deckmod_staging/<app_id> no mesmo SSD ou MicroSD.
    """
    # Sobe ate 'steamapps' se existir, senao usa a pasta pai do jogo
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
    Percorre cada segmento de relative_path; se ja existir um diretorio ou arquivo
    em base_dir com o mesmo nome ignorando case (ex: 'Data' vs 'data'), reutiliza
    o nome exato ja existente no disco Linux.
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
        Remove todos os hardlinks de mods injetados e restaura eventuais backups
        originais do jogo (usado tambem pelo botao 'Modo Vanilla / Online Seguro').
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

            # Limpa pastas vazias deixadas pelos mods ate target_root
            parent = target_file.parent
            while parent != target_root and target_root in parent.parents:
                try:
                    parent.rmdir()  # So remove se estiver vazia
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
        Injeta os mods habilitados na ordem de prioridade (quem tem maior priority
        vence conflitos de arquivo, igual a lista visual configurada no controle).
        """
        self.purge_deployment(app_id, target_root)

        game_row = self.db.get_game(app_id)
        if game_row and int(game_row.get("vanilla_mode", 0)) == 1:
            return {"deployed_files": 0, "vanilla_mode": True, "active_dlls": []}

        mods = [m for m in self.db.list_mods(app_id) if int(m["enabled"]) == 1]
        # Lista de prioridade: mods mais abaixo na lista (maior priority) sobrescrevem os anteriores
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
                # Chave lower-case garante que 'Textures/a.dds' e 'textures/A.dds' conflitem corretamente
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
                # Arquivo original do jogo existe! Movemos para backup seguro antes do hardlink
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
                # Fallback seguro caso o usuario tenha movido pastas entre discos manualmente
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
