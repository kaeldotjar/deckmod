#!/usr/bin/env python3
"""
Handler CLI invocado pelo xdg-open no SteamOS quando o usuario clica em
"Slow Download" no navegador interno do Steam (gera um link nxm://...).

Envia a URI para o servidor Unix Domain Socket do backend DeckMod sem precisar
de root nem reiniciar processos.
"""

from __future__ import annotations

import json
import os
import socket
import sys
from pathlib import Path


def get_socket_path() -> Path:
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
    return Path(runtime_dir) / "deckmod_nxm.sock"


def send_nxm_uri(uri: str) -> int:
    if not uri.startswith("nxm://"):
        sys.stderr.write(f"URI invalida (esperado nxm://): {uri}\n")
        return 1

    sock_path = get_socket_path()
    if not sock_path.exists():
        # Fallback: grava em fila em disco caso o backend esteja reiniciando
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
        sys.stderr.write("Uso: nxm_handler.py <nxm://...>\n")
        sys.exit(1)
    sys.exit(send_nxm_uri(sys.argv[1]))
