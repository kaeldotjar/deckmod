"""
Local IPC server and automatic nxm:// protocol registration on SteamOS.

Runs 100% in user space (/home/deck/.local/share/applications),
requiring zero root access and surviving immutable SteamOS A/B updates.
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
    Parses nxm:// links in the format:
    nxm://skyrimspecialedition/mods/12604/files/35407?key=XYZ&expires=1700000000&user_id=1234
    """
    parsed = urlparse(uri.strip())
    if parsed.scheme.lower() != "nxm":
        raise ValueError(f"Invalid scheme in NXM URI: {uri}")

    nexus_domain = parsed.netloc.lower()
    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) < 4 or parts[0] != "mods" or parts[2] != "files":
        raise ValueError(f"Unexpected NXM URI path: {uri}")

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


def get_nxm_socket_path() -> Path:
    """
    Resolves a deterministic, user-writable Unix Domain Socket path shared by both
    the Decky sandboxed backend (uid=1000, which may inherit root's XDG_RUNTIME_DIR)
    and Steam's xdg-open handler.
    """
    if hasattr(os, "getuid"):
        uid = os.getuid()
        user_run_dir = Path(f"/run/user/{uid}")
        if user_run_dir.is_dir() and os.access(user_run_dir, os.W_OK):
            return user_run_dir / "deckmod_nxm.sock"
        return Path("/tmp") / f"deckmod_nxm_{uid}.sock"

    runtime_dir = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
    return Path(runtime_dir) / "deckmod_nxm.sock"


def register_steamos_nxm_handler(handler_script: Path) -> bool:
    """
    Registers ~/.local/share/applications/deckmod-nxm.desktop as the default
    handler for x-scheme-handler/nxm on Linux / SteamOS without requiring root
    or modifying root-owned plugin files.
    """
    if os.name != "posix":
        return False

    try:
        apps_dir = Path.home() / ".local" / "share" / "applications"
        apps_dir.mkdir(parents=True, exist_ok=True)
        desktop_file = apps_dir / "deckmod-nxm.desktop"

        # Note: Do NOT call handler_script.chmod() here! Decky Loader extracts
        # plugin files as root:root and runs non-root plugins as 'deck' (uid=1000),
        # so chmod() raises PermissionError. Invoking via '/usr/bin/env python3'
        # works even without modifying file ownership/mode.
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
    except OSError:
        return False

    for cmd in (
        ["xdg-mime", "default", "deckmod-nxm.desktop", "x-scheme-handler/nxm"],
        ["update-desktop-database", str(apps_dir)],
    ):
        try:
            subprocess.run(cmd, check=False, timeout=5)
        except (OSError, subprocess.SubprocessError):
            pass

    return True


class NxmSocketServer:
    """Listens for nxm:// links captured from Steam's built-in browser."""

    def __init__(self, on_nxm_received: Callable[[ParsedNxmUri], Awaitable[None]]) -> None:
        self._on_nxm_received = on_nxm_received
        self._server: asyncio.AbstractServer | None = None
        self.socket_path = get_nxm_socket_path()

    async def start(self) -> None:
        if os.name != "posix" or not hasattr(asyncio, "start_unix_server"):
            return

        try:
            if self.socket_path.exists():
                self.socket_path.unlink()
        except OSError:
            pass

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
            self._server = None
        try:
            if self.socket_path.exists():
                self.socket_path.unlink()
        except OSError:
            pass
