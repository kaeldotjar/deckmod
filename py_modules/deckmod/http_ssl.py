"""
Verified TLS/HTTPS helper for Decky Loader's PyInstaller Python environment on SteamOS.

Why this is needed:
Decky Loader's frozen `PluginLoader` binary bundles its own `libssl.so.3` whose compiled-in
OpenSSL CA path does not match Arch Linux / SteamOS (`/etc/ssl/certs/ca-certificates.crt`),
causing default `urllib.request.urlopen` calls to fail with `CERTIFICATE_VERIFY_FAILED`.
This module builds a strict, verified `ssl.SSLContext` backed by Decky's bundled `certifi`
CA store and/or SteamOS's system CA bundle.
"""

from __future__ import annotations

import shutil
import ssl
import urllib.request
from pathlib import Path


_CACHED_SSL_CONTEXT: ssl.SSLContext | None = None


def get_ssl_context() -> ssl.SSLContext:
    global _CACHED_SSL_CONTEXT
    if _CACHED_SSL_CONTEXT is not None:
        return _CACHED_SSL_CONTEXT

    ca_candidates: list[str] = []

    try:
        import certifi  # type: ignore[import-not-found]

        certifi_ca = certifi.where()
        if certifi_ca and Path(certifi_ca).is_file():
            ca_candidates.append(certifi_ca)
    except Exception:  # noqa: BLE001
        pass

    for sys_ca in (
        "/etc/ssl/certs/ca-certificates.crt",
        "/etc/ca-certificates/extracted/tls-ca-bundle.pem",
        "/etc/pki/tls/certs/ca-bundle.crt",
    ):
        if Path(sys_ca).is_file() and sys_ca not in ca_candidates:
            ca_candidates.append(sys_ca)

    if ca_candidates:
        ctx = ssl.create_default_context(cafile=ca_candidates[0])
        for extra_ca in ca_candidates[1:]:
            try:
                ctx.load_verify_locations(cafile=extra_ca)
            except ssl.SSLError:
                pass
    else:
        ctx = ssl.create_default_context()

    _CACHED_SSL_CONTEXT = ctx
    return ctx


def download_https_file(
    url: str,
    dest_path: Path,
    timeout: int = 120,
    user_agent: str = "DeckMod (SteamOS; DeckyLoader)",
) -> None:
    """Streams an HTTPS download to `dest_path` using the verified SteamOS SSLContext."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": user_agent}, method="GET")
    with urllib.request.urlopen(req, timeout=timeout, context=get_ssl_context()) as resp:
        with dest_path.open("wb") as out_fh:
            shutil.copyfileobj(resp, out_fh, length=1024 * 1024)
