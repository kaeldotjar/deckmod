#!/usr/bin/env python3
"""
Official packager for the DeckMod plugin for direct installation in Decky Loader
(Steam Deck -> Developer -> Install Plugin from ZIP / URL).

Key features:
1. Enforces Unix attributes (create_system=3, mode 0755 for `bin/*` and `scripts/*.py`)
   even when the ZIP is built on Windows, ensuring SteamOS extracts executables with `+x`.
2. With `--download-7zz`, automatically downloads and extracts the official static
   Linux x86_64 7-Zip binary (`bin/7zz`) so the plugin extracts .7z/.rar/.zip on
   SteamOS without relying on `pacman` or losing packages across OS updates.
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

    print(f"Downloading static Linux x86_64 7zz from {SEVENZIP_LINUX_X64_URL}...")
    with tempfile.TemporaryDirectory() as tmp:
        tar_path = Path(tmp) / "7z-linux-x64.tar.xz"
        urllib.request.urlretrieve(SEVENZIP_LINUX_X64_URL, str(tar_path))
        with tarfile.open(tar_path, mode="r:xz") as tf:
            member = next((m for m in tf.getmembers() if m.name.endswith("7zz")), None)
            if member is None:
                raise RuntimeError("Binary '7zz' not found in official tar.xz archive.")
            extracted = tf.extractfile(member)
            if extracted is None:
                raise RuntimeError("Failed to read '7zz' stream from archive.")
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
                "dist/index.js not found! Run 'pnpm install && pnpm run build' before packaging "
                "(or pass --allow-placeholder-dist for packager tests)."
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
    parser = argparse.ArgumentParser(description="Package the DeckMod plugin into a Decky Loader .zip")
    parser.add_argument(
        "--download-7zz",
        action="store_true",
        help="Download static Linux x86_64 7zz binary into bin/7zz before packaging",
    )
    parser.add_argument(
        "--allow-placeholder-dist",
        action="store_true",
        help="Allow building a test ZIP before compiling the Rollup frontend",
    )
    args = parser.parse_args()

    project_root = Path(__file__).resolve().parents[1]
    if args.download_7zz:
        download_static_linux_7zz(project_root / "bin")

    zip_file = build_decky_plugin_zip(
        project_root,
        allow_placeholder_dist=args.allow_placeholder_dist,
    )
    print(f"Decky Loader package built successfully: {zip_file}")


if __name__ == "__main__":
    main()
