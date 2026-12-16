"""
Servidor IPC local e registro automatico do protocolo nxm:// no SteamOS.

Funciona 100% em espaco de usuario (/home/deck/.local/share/applications),
sem exigir root e sobrevivendo as atualizacoes A/B imutaveis do SteamOS.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable
from urllib.parse import parse_qs, urlparse


@dataclass(frozen=True)
class ParsedNxmUri:
    raw_uri: str
    nexus_domain: str
    mod_id: int
    file_id: int
    key: str | None
    expires: int | None
    user_id: int | None


def parse_nxm_uri(uri: str) -> ParsedNxmUri:
    """
    Faz o parse de links no formato:
    nxm://skyrimspecialedition/mods/12604/files/35407?key=XYZ&expires=1700000000&user_id=1234
    """
    parsed = urlparse(uri.strip())
    if parsed.scheme.lower() != "nxm":
        raise ValueError(f"Esquema invalido em URI NXM: {uri}")

    nexus_domain = parsed.netloc.lower()
    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) < 4 or parts[0] != "mods" or parts[2] != "files":
        raise ValueError(f"Caminho NXM inesperado: {uri}")

    mod_id = int(parts[1])
    file_id = int(parts[3])
    qs = parse_qs(parsed.query)

    key = qs.get("key", [None])[0]
    expires_raw = qs.get("expires", [None])[0]
    user_raw = qs.get("user_id", [None])[0]

    return ParsedNxmUri(
        raw_uri=uri.strip(),
        nexus_domain=nexus_domain,
        mod_id=mod_id,
        file_id=file_id,
        key=key,
        expires=int(expires_raw) if expires_raw else None,
        user_id=int(user_raw) if user_raw else None,
    )


def register_steamos_nxm_handler(handler_script: Path) -> bool:
    """
    Registra ~/.local/share/applications/deckmod-nxm.desktop como handler padrao
    para x-scheme-handler/nxm no Linux / SteamOS.
    """
    if os.name != "posix":
        return False

    apps_dir = Path.home() / ".local" / "share" / "applications"
    apps_dir.mkdir(parents=True, exist_ok=True)
    desktop_file = apps_dir / "deckmod-nxm.desktop"

    handler_script.chmod(0o755)
    desktop_contents = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=DeckMod NXM Handler\n"
        f'Exec=/usr/bin/env python3 "{handler_script}" %u\n'
        "StartupNotify=false\n"
        "NoDisplay=true\n"
        "MimeType=x-scheme-handler/nxm;\n"
    )
    desktop_file.write_text(desktop_contents, encoding="utf-8")

    subprocess.run(
        ["xdg-mime", "default", "deckmod-nxm.desktop", "x-scheme-handler/nxm"],
        check=False,
    )
    subprocess.run(
        ["update-desktop-database", str(apps_dir)],
        check=False,
    )
    return True


class NxmSocketServer:
    """Escuta links nxm:// capturados pelo navegador interno do Steam."""

    def __init__(self, on_nxm_received: Callable[[ParsedNxmUri], Awaitable[None]]) -> None:
        self._on_nxm_received = on_nxm_received
        self._server: asyncio.AbstractServer | None = None
        runtime_dir = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
        self.socket_path = Path(runtime_dir) / "deckmod_nxm.sock"

    async def start(self) -> None:
        if os.name != "posix" or not hasattr(asyncio, "start_unix_server"):
            return

        if self.socket_path.exists():
            self.socket_path.unlink()

        self._server = await asyncio.start_unix_server(
            self._handle_client, path=str(self.socket_path)
        )

    async def _handle_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            raw = await reader.read(8192)
            if raw:
                data = json.loads(raw.decode("utf-8"))
                parsed = parse_nxm_uri(data["uri"])
                await self._on_nxm_received(parsed)
        finally:
            writer.close()
            await writer.wait_closed()

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
        if self.socket_path.exists():
            self.socket_path.unlink()
