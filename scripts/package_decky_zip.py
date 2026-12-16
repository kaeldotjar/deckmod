#!/usr/bin/env python3
"""
Empacotador oficial do plugin DeckMod para instalacao direta no Decky Loader
(Steam Deck -> Developer -> Install Plugin from ZIP).

Diferenciais importantes:
1. Forca atributos Unix (create_system=3, permissao 0755 para `bin/*` e `scripts/*.py`)
   mesmo quando o ZIP e gerado no Windows! Sem isso, o SteamOS extrai binarios sem `+x`.
2. Com `--download-7zz`, baixa e extrai automaticamente o binario estatico oficial
   Linux x86_64 do 7-Zip (`bin/7zz`) para que o plugin extraia .7z/.rar/.zip no
   SteamOS sem depender de `pacman` nem perder pacotes em updates do sistema.
"""

from __future__ import annotations

import argparse
import json
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path


SEVENZIP_LINUX_X64_URL = "https://github.com/ip7z/7zip/releases/download/24.09/7z2409-linux-x64.tar.xz"

RUNTIME_PATHS = [
    "plugin.json",
    "package.json",
    "main.py",
    "README.md",
    "LICENSE",
    "dist",
    "py_modules",
    "scripts/nxm_handler.py",
    "bin",
]


def download_static_linux_7zz(bin_dir: Path) -> Path:
    bin_dir.mkdir(parents=True, exist_ok=True)
    target_7zz = bin_dir / "7zz"
    if target_7zz.exists() and target_7zz.stat().st_size > 500_000:
        return target_7zz

    print(f"Baixando 7zz estatico Linux x86_64 de {SEVENZIP_LINUX_X64_URL}...")
    with tempfile.TemporaryDirectory() as tmp:
        tar_path = Path(tmp) / "7z-linux-x64.tar.xz"
        urllib.request.urlretrieve(SEVENZIP_LINUX_X64_URL, str(tar_path))
        with tarfile.open(tar_path, mode="r:xz") as tf:
            member = next((m for m in tf.getmembers() if m.name.endswith("7zz")), None)
            if member is None:
                raise RuntimeError("Binario '7zz' nao encontrado no arquivo tar.xz oficial.")
            extracted = tf.extractfile(member)
            if extracted is None:
                raise RuntimeError("Falha ao ler stream de '7zz'.")
            target_7zz.write_bytes(extracted.read())

    return target_7zz


def _should_be_executable(rel_posix: str) -> bool:
    return rel_posix.startswith("bin/") or (
        rel_posix.startswith("scripts/") and rel_posix.endswith(".py")
    )


def build_decky_plugin_zip(
    project_root: Path,
    output_dir: Path | None = None,
    allow_placeholder_dist: bool = False,
) -> Path:
    plugin_meta = json.loads((project_root / "plugin.json").read_text(encoding="utf-8"))
    pkg_meta = json.loads((project_root / "package.json").read_text(encoding="utf-8"))

    plugin_folder_name = str(plugin_meta["name"])
    version = str(pkg_meta.get("version", "0.1.0"))

    dist_index = project_root / "dist" / "index.js"
    if not dist_index.exists():
        if not allow_placeholder_dist:
            raise FileNotFoundError(
                "dist/index.js nao encontrado! Rode 'pnpm install && pnpm run build' antes de empacotar "
                "(ou passe --allow-placeholder-dist para testes do empacotador)."
            )
        dist_index.parent.mkdir(parents=True, exist_ok=True)
        dist_index.write_text("// Placeholder bundle for packaging test\n", encoding="utf-8")

    out_dir = output_dir or (project_root / "out")
    out_dir.mkdir(parents=True, exist_ok=True)
    zip_path = out_dir / f"{plugin_folder_name}-v{version}.zip"

    files_to_pack: list[Path] = []
    for rel_entry in RUNTIME_PATHS:
        candidate = project_root / rel_entry
        if not candidate.exists():
            continue
        if candidate.is_file():
            files_to_pack.append(candidate)
        else:
            for sub in sorted(candidate.rglob("*")):
                if sub.is_file() and "__pycache__" not in sub.parts and not sub.name.endswith(".pyc"):
                    files_to_pack.append(sub)

    with zipfile.ZipFile(zip_path, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in files_to_pack:
            rel_posix = file_path.relative_to(project_root).as_posix()
            arcname = f"{plugin_folder_name}/{rel_posix}"

            info = zipfile.ZipInfo(arcname)
            info.date_time = (2026, 1, 1, 0, 0, 0)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3  # 3 = Unix
            unix_mode = 0o100755 if _should_be_executable(rel_posix) else 0o100644
            info.external_attr = unix_mode << 16

            zf.writestr(info, file_path.read_bytes())

    return zip_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Empacota o plugin DeckMod em .zip para Decky Loader")
    parser.add_argument(
        "--download-7zz",
        action="store_true",
        help="Baixa o binario estatico Linux x86_64 do 7zz para bin/7zz antes de empacotar",
    )
    parser.add_argument(
        "--allow-placeholder-dist",
        action="store_true",
        help="Permite gerar o ZIP de teste mesmo antes de compilar o frontend Rollup",
    )
    args = parser.parse_args()

    project_root = Path(__file__).resolve().parents[1]
    if args.download_7zz:
        download_static_linux_7zz(project_root / "bin")

    zip_file = build_decky_plugin_zip(
        project_root,
        allow_placeholder_dist=args.allow_placeholder_dist,
    )
    print(f"Pacote Decky Loader gerado com sucesso: {zip_file}")


if __name__ == "__main__":
    main()
