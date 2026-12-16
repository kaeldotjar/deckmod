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

import base64
from collections import OrderedDict
import shutil
import ssl
import urllib.parse
import urllib.request
from pathlib import Path


_CACHED_SSL_CONTEXT: ssl.SSLContext | None = None
_THUMBNAIL_CACHE: OrderedDict[str, str] = OrderedDict()
_THUMBNAIL_CACHE_MAX = 160
_ALLOWED_IMAGE_HOST_SUFFIXES = (".nexusmods.com", ".nexus-cdn.com", "nexusmods.com")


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


def fetch_nexus_image_data_uri(
    image_url: str,
    timeout: int = 10,
    max_bytes: int = 2 * 1024 * 1024,
) -> str | None:
    """
    Downloads a Nexus Mods thumbnail via Python's verified SSLContext and encodes it
    as a Base64 `data:image/...;base64,...` URI so Steam Gaming Mode's Chromium CEF
    renders it cleanly without `img-src` CSP blocks on external CDN domains.
    """
    clean_url = (image_url or "").strip()
    if not clean_url:
        return None

    cached = _THUMBNAIL_CACHE.get(clean_url)
    if cached is not None:
        _THUMBNAIL_CACHE.move_to_end(clean_url)
        return cached

    parsed = urllib.parse.urlparse(clean_url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not any(
        host == s.lstrip(".") or host.endswith(s) for s in _ALLOWED_IMAGE_HOST_SUFFIXES
    ):
        return None

    try:
        req = urllib.request.Request(
            clean_url,
            headers={"User-Agent": "DeckMod (SteamOS; DeckyLoader)"},
            method="GET",
        )
        with urllib.request.urlopen(req, timeout=timeout, context=get_ssl_context()) as resp:
            raw = resp.read(max_bytes + 1)
            if not raw or len(raw) > max_bytes:
                return None
            content_type = (resp.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
    except Exception:  # noqa: BLE001
        return None

    if not content_type.startswith("image/"):
        lower_path = parsed.path.lower()
        if lower_path.endswith(".png"):
            content_type = "image/png"
        elif lower_path.endswith(".webp"):
            content_type = "image/webp"
        elif lower_path.endswith(".gif"):
            content_type = "image/gif"
        else:
            content_type = "image/jpeg"

    encoded = base64.b64encode(raw).decode("ascii")
    data_uri = f"data:{content_type};base64,{encoded}"

    _THUMBNAIL_CACHE[clean_url] = data_uri
    if len(_THUMBNAIL_CACHE) > _THUMBNAIL_CACHE_MAX:
        _THUMBNAIL_CACHE.popitem(last=False)

    return data_uri
