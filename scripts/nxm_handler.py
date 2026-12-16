#!/usr/bin/env python3
"""
CLI handler invoked by xdg-open on SteamOS when the user clicks
"Slow Download" in Steam's built-in browser (emitting an nxm://... URI).

Forwards the URI to DeckMod's Unix Domain Socket server without requiring
root privileges or restarting processes.
"""

from __future__ import annotations

import json
import os
import socket
import sys
from pathlib import Path


def get_socket_path() -> Path:
    if hasattr(os, "getuid"):
        uid = os.getuid()
        user_run_dir = Path(f"/run/user/{uid}")
        if user_run_dir.is_dir() and os.access(user_run_dir, os.W_OK):
            return user_run_dir / "deckmod_nxm.sock"
        return Path("/tmp") / f"deckmod_nxm_{uid}.sock"
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
    return Path(runtime_dir) / "deckmod_nxm.sock"


def send_nxm_uri(uri: str) -> int:
    if not uri.startswith("nxm://"):
        sys.stderr.write(f"Invalid URI (expected nxm://): {uri}\n")
        return 1

    sock_path = get_socket_path()
    if not sock_path.exists():
        # Fallback: append to disk queue in case the backend is restarting
        fallback_dir = Path.home() / ".local" / "share" / "deckmod" / "pending_nxm"
        fallback_dir.mkdir(parents=True, exist_ok=True)
        queue_file = fallback_dir / "uris.jsonl"
        with queue_file.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"uri": uri}) + "\n")
        return 0

    payload = json.dumps({"uri": uri}).encode("utf-8")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(3.0)
        client.connect(str(sock_path))
        client.sendall(payload)
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.stderr.write("Usage: nxm_handler.py <nxm://...>\n")
        sys.exit(1)
    sys.exit(send_nxm_uri(sys.argv[1]))
