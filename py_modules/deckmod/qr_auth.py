"""
Ephemeral local network (LAN/Wi-Fi) HTTP server to authenticate a Free Nexus Mods
account by scanning a QR Code with a phone.

Security:
- Listens only during the pairing window (auto-expires after 5 minutes).
- Protected by a single-use cryptographic URL token (?t=...) + 4-digit visual PIN.
- Validates the API Key before shutting down: if the user pastes the wrong key on
  their phone, they can retry on the same screen; once validated, the TCP port closes immediately.
"""

from __future__ import annotations

import asyncio
import html
import json
import re
import secrets
import socket
import subprocess
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable
from urllib.parse import parse_qs, urlparse

from .qr_svg import generate_qr_svg_data_uri, generate_qr_svg_parts


def detect_lan_ipv4() -> str:
    """
    Discovers the active Wi-Fi/LAN IPv4 address without transmitting packets.
    Uses unicast targets (never broadcast addresses like 10.255.255.255, which raise
    EACCES without SO_BROADCAST on Linux) and falls back to `ip -4 -o addr` on SteamOS.
    """
    for probe_ip in ("8.8.8.8", "1.1.1.1", "192.168.1.1"):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect((probe_ip, 80))
                ip = str(s.getsockname()[0])
                if ip and not ip.startswith("127."):
                    return ip
        except OSError:
            continue

    try:
        proc = subprocess.run(
            ["ip", "-4", "-o", "addr", "show", "scope", "global"],
            capture_output=True,
            text=True,
            check=False,
            timeout=2,
        )
        for match in re.finditer(r"inet\s+(\d+\.\d+\.\d+\.\d+)/", proc.stdout):
            candidate = match.group(1)
            if not candidate.startswith("127."):
                return candidate
    except (OSError, subprocess.SubprocessError):
        pass

    try:
        hostname_ip = socket.gethostbyname(socket.gethostname())
        if hostname_ip and not hostname_ip.startswith("127."):
            return hostname_ip
    except OSError:
        pass

    return "127.0.0.1"


@dataclass
class PairingSessionInfo:
    url: str
    pin: str
    qr_svg_data_uri: str
    qr_svg_path: str
    qr_viewbox_size: int
    expires_in_seconds: int
    lan_ip: str
    port: int


def _render_mobile_html(token: str, pin: str) -> str:
    safe_token = html.escape(token, quote=True)
    safe_pin = html.escape(pin)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1" />
  <title>DeckMod - Nexus Mods Login</title>
  <style>
    * {{ box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }}
    body {{ margin: 0; background: #0e141b; color: #eef2f7; padding: 20px; display: flex; justify-content: center; }}
    .card {{ width: 100%; max-width: 420px; background: #1b2838; border-radius: 16px; padding: 22px; box-shadow: 0 12px 32px rgba(0,0,0,0.45); }}
    .badge {{ display: inline-block; background: #2a475e; color: #66c0f4; font-weight: 700; font-size: 13px; padding: 6px 12px; border-radius: 999px; margin-bottom: 12px; }}
    h1 {{ font-size: 21px; margin: 0 0 8px 0; }}
    p {{ font-size: 14px; line-height: 1.45; color: #b8c6d4; margin: 0 0 16px 0; }}
    .pin-box {{ background: #0e141b; border: 1px solid #2a475e; border-radius: 12px; padding: 12px; text-align: center; margin-bottom: 18px; }}
    .pin-label {{ font-size: 12px; color: #8f98a0; text-transform: uppercase; letter-spacing: 0.08em; }}
    .pin-code {{ font-size: 28px; font-weight: 800; letter-spacing: 0.22em; color: #a4d007; margin-top: 4px; }}
    .btn {{ display: block; width: 100%; text-align: center; text-decoration: none; border: none; border-radius: 10px; padding: 14px 16px; font-size: 15px; font-weight: 700; cursor: pointer; transition: opacity 0.15s; }}
    .btn-nexus {{ background: #da8e35; color: #111; margin-bottom: 18px; }}
    .btn-submit {{ background: #1a9fff; color: #fff; margin-top: 12px; }}
    .btn:disabled {{ opacity: 0.5; cursor: not-allowed; }}
    label {{ display: block; font-size: 13px; font-weight: 600; margin-bottom: 6px; color: #dce4ec; }}
    .input-row {{ display: flex; gap: 8px; }}
    input {{ flex: 1; background: #0e141b; border: 1px solid #3d566e; color: #fff; border-radius: 10px; padding: 12px; font-size: 15px; outline: none; }}
    input:focus {{ border-color: #66c0f4; }}
    .btn-paste {{ background: #2a475e; color: #fff; border: none; border-radius: 10px; padding: 0 14px; font-weight: 600; cursor: pointer; }}
    .status {{ margin-top: 14px; padding: 12px; border-radius: 10px; font-size: 14px; display: none; }}
    .status.err {{ display: block; background: rgba(220, 53, 69, 0.2); border: 1px solid #dc3545; color: #ff9aa2; }}
    .status.ok {{ display: block; background: rgba(164, 208, 7, 0.18); border: 1px solid #a4d007; color: #d6f589; }}
  </style>
</head>
<body>
  <div class="card">
    <span class="badge">DeckMod &bull; SteamOS</span>
    <h1>Connect Nexus Mods Account</h1>
    <p>Verify that the PIN below matches the one displayed on your Steam Deck screen:</p>
    <div class="pin-box">
      <div class="pin-label">Confirmation PIN</div>
      <div class="pin-code">{safe_pin}</div>
    </div>

    <a class="btn btn-nexus" href="https://www.nexusmods.com/users/myaccount?tab=api+access" target="_blank" rel="noopener noreferrer">
      1. Open Nexus API Key Page
    </a>
    <p style="font-size:13px; margin-top:-8px;">Scroll to the bottom of the Nexus page under <strong>Personal API Key</strong>, copy the key, and paste it below:</p>

    <form id="authForm">
      <label for="apiKey">Personal API Key</label>
      <div class="input-row">
        <input id="apiKey" name="apiKey" type="password" placeholder="Paste your key here..." autocomplete="off" required />
        <button type="button" class="btn-paste" id="pasteBtn">Paste</button>
      </div>
      <button type="submit" class="btn btn-submit" id="submitBtn">2. Send to Steam Deck</button>
    </form>
    <div id="statusBox" class="status"></div>
  </div>

  <script>
    const token = "{safe_token}";
    const input = document.getElementById("apiKey");
    const pasteBtn = document.getElementById("pasteBtn");
    const submitBtn = document.getElementById("submitBtn");
    const statusBox = document.getElementById("statusBox");

    pasteBtn.addEventListener("click", async () => {{
      try {{
        const text = await navigator.clipboard.readText();
        if (text) input.value = text.trim();
      }} catch (_) {{
        input.focus();
      }}
    }});

    document.getElementById("authForm").addEventListener("submit", async (e) => {{
      e.preventDefault();
      const key = input.value.trim();
      if (!key) return;
      submitBtn.disabled = true;
      submitBtn.textContent = "Validating with Nexus Mods...";
      statusBox.className = "status";

      try {{
        const resp = await fetch("/a", {{
          method: "POST",
          headers: {{ "Content-Type": "application/json" }},
          body: JSON.stringify({{ token: token, api_key: key }})
        }});
        const data = await resp.json();
        if (!resp.ok || !data.ok) {{
          throw new Error(data.error || "Invalid key or rejected by Nexus.");
        }}
        statusBox.className = "status ok";
        statusBox.textContent = "Connected as " + data.user_name + " (" + (data.is_premium ? "Premium" : "Free Account") + ")! You may now close this tab.";
        submitBtn.textContent = "Steam Deck Connected!";
      }} catch (err) {{
        statusBox.className = "status err";
        statusBox.textContent = err.message;
        submitBtn.disabled = false;
        submitBtn.textContent = "2. Send to Steam Deck";
      }}
    }});
  </script>
</body>
</html>
"""


class QrPairingServer:
    def __init__(
        self,
        on_validate_and_save_key: Callable[[str], Awaitable[dict[str, Any]]],
        on_pairing_complete: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
        ttl_seconds: int = 300,
    ) -> None:
        self._on_validate_and_save_key = on_validate_and_save_key
        self._on_pairing_complete = on_pairing_complete
        self._ttl_seconds = ttl_seconds

        self._server: asyncio.AbstractServer | None = None
        self._expiry_task: asyncio.Task[None] | None = None
        self._token: str = ""
        self._pin: str = ""
        self._expires_at: float = 0.0
        self._lan_ip: str = "127.0.0.1"
        self._port: int = 0

    @property
    def is_running(self) -> bool:
        return self._server is not None and time.monotonic() < self._expires_at

    async def start_session(self, host_override: str | None = None) -> PairingSessionInfo:
        await self.stop()

        self._token = secrets.token_urlsafe(12)
        self._pin = f"{secrets.randbelow(9000) + 1000}"
        self._lan_ip = host_override or detect_lan_ipv4()

        self._server = await asyncio.start_server(
            self._handle_http_client, host="0.0.0.0", port=0
        )
        sockets = self._server.sockets or []
        self._port = int(sockets[0].getsockname()[1]) if sockets else 0
        self._expires_at = time.monotonic() + self._ttl_seconds
        self._expiry_task = asyncio.create_task(self._auto_expire_loop())

        url = f"http://{self._lan_ip}:{self._port}/a?t={self._token}"
        qr_path, qr_size = generate_qr_svg_parts(url)
        qr_svg = generate_qr_svg_data_uri(url)

        return PairingSessionInfo(
            url=url,
            pin=self._pin,
            qr_svg_data_uri=qr_svg,
            qr_svg_path=qr_path,
            qr_viewbox_size=qr_size,
            expires_in_seconds=self._ttl_seconds,
            lan_ip=self._lan_ip,
            port=self._port,
        )

    async def stop(self) -> None:
        if self._expiry_task is not None and not self._expiry_task.done():
            self._expiry_task.cancel()
        self._expiry_task = None

        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

        self._token = ""
        self._pin = ""
        self._expires_at = 0.0

    async def _auto_expire_loop(self) -> None:
        try:
            await asyncio.sleep(self._ttl_seconds)
            await self.stop()
        except asyncio.CancelledError:
            return

    async def _handle_http_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            header_bytes = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=5.0)
            header_text = header_bytes.decode("latin-1")
            lines = header_text.split("\r\n")
            request_line = lines[0].split(" ")
            if len(request_line) < 2:
                await self._send_response(writer, 400, "text/plain", b"Bad Request")
                return

            method, raw_target = request_line[0].upper(), request_line[1]
            headers: dict[str, str] = {}
            for line in lines[1:]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    headers[k.strip().lower()] = v.strip()

            content_len = int(headers.get("content-length", "0"))
            if content_len > 16384:
                await self._send_response(writer, 413, "text/plain", b"Payload Too Large")
                return

            body_bytes = (
                await asyncio.wait_for(reader.readexactly(content_len), timeout=5.0)
                if content_len > 0
                else b""
            )

            parsed = urlparse(raw_target)
            if method == "GET" and parsed.path == "/a":
                qs = parse_qs(parsed.query)
                req_token = qs.get("t", [""])[0]
                if not self.is_running or not secrets.compare_digest(req_token, self._token):
                    await self._send_response(
                        writer,
                        403,
                        "text/plain; charset=utf-8",
                        b"Session expired or invalid QR Code. Please generate a new QR Code on your Steam Deck.",
                    )
                    return

                page = _render_mobile_html(self._token, self._pin).encode("utf-8")
                await self._send_response(writer, 200, "text/html; charset=utf-8", page)
                return

            if method == "POST" and parsed.path == "/a":
                payload = json.loads(body_bytes.decode("utf-8") or "{}")
                req_token = str(payload.get("token") or "")
                api_key = str(payload.get("api_key") or "").strip()

                if not self.is_running or not secrets.compare_digest(req_token, self._token):
                    await self._send_json(writer, 403, {"ok": False, "error": "QR Code session expired."})
                    return

                if len(api_key) < 16:
                    await self._send_json(writer, 400, {"ok": False, "error": "API Key appears too short."})
                    return

                try:
                    user_info = await self._on_validate_and_save_key(api_key)
                except Exception as exc:  # noqa: BLE001
                    await self._send_json(
                        writer,
                        400,
                        {"ok": False, "error": f"Failed to validate with Nexus Mods: {exc}"},
                    )
                    return

                await self._send_json(
                    writer,
                    200,
                    {
                        "ok": True,
                        "user_name": user_info.get("name"),
                        "is_premium": bool(user_info.get("is_premium", False)),
                    },
                )
                if self._on_pairing_complete is not None:
                    await self._on_pairing_complete(user_info)
                # Shut down the ephemeral server right after sending the response
                asyncio.get_running_loop().call_later(0.25, lambda: asyncio.create_task(self.stop()))
                return

            await self._send_response(writer, 404, "text/plain", b"Not Found")
        except Exception:  # noqa: BLE001
            return
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:  # noqa: BLE001
                pass

    @staticmethod
    async def _send_response(
        writer: asyncio.StreamWriter, status: int, content_type: str, body: bytes
    ) -> None:
        reasons = {200: "OK", 400: "Bad Request", 403: "Forbidden", 404: "Not Found", 413: "Payload Too Large"}
        reason = reasons.get(status, "OK")
        head = (
            f"HTTP/1.1 {status} {reason}\r\n"
            f"Content-Type: {content_type}\r\n"
            f"Content-Length: {len(body)}\r\n"
            "Cache-Control: no-store\r\n"
            "Connection: close\r\n\r\n"
        ).encode("ascii")
        writer.write(head + body)
        await writer.drain()

    @classmethod
    async def _send_json(
        cls, writer: asyncio.StreamWriter, status: int, data: dict[str, Any]
    ) -> None:
        raw = json.dumps(data).encode("utf-8")
        await cls._send_response(writer, status, "application/json; charset=utf-8", raw)
