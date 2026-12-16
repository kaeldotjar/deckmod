from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR))
sys.path.insert(0, str(ROOT_DIR / "py_modules"))

import main as plugin_main
from deckmod.qr_auth import QrPairingServer
from deckmod.qr_svg import build_qr_matrix, generate_qr_svg_data_uri, generate_qr_svg_parts


class QrPairingTests(unittest.IsolatedAsyncioTestCase):
    def test_qr_matrix_structure_and_svg_uri(self) -> None:
        url = "http://192.168.1.42:51234/a?t=AbCdEf1234567890"
        matrix = build_qr_matrix(url)
        size = len(matrix)
        self.assertIn(size, (29, 33))
        self.assertTrue(all(len(row) == size for row in matrix))

        # Verify outer corners (7x7) of the 3 Finder Patterns + mandatory Dark Module
        for top, left in ((0, 0), (0, size - 7), (size - 7, 0)):
            self.assertTrue(matrix[top][left])
            self.assertTrue(matrix[top][left + 6])
            self.assertTrue(matrix[top + 6][left])
            self.assertTrue(matrix[top + 3][left + 3])  # 3x3 dark center
            self.assertFalse(matrix[top + 1][left + 1])  # Light inner ring

        self.assertTrue(matrix[size - 8][8])  # Mandatory ISO/IEC 18004 Dark Module

        data_uri = generate_qr_svg_data_uri(url)
        self.assertTrue(data_uri.startswith("data:image/svg+xml;utf8,"))
        self.assertIn("%3Csvg", data_uri)

        svg_path, viewbox_size = generate_qr_svg_parts(url)
        self.assertTrue(svg_path.startswith("M"))
        self.assertEqual(viewbox_size, size + 8)

    async def test_decky_uninstantiated_plugin_class_qr_rpc(self) -> None:
        """
        Decky Loader's sandboxed_plugin.py passes the uninstantiated `Plugin` class
        itself as `self` (e.g. `await Plugin._main(Plugin)` and `await Plugin.start_qr_pairing(Plugin)`).
        Verify that QR pairing starts, serves HTML, and stops cleanly in that exact mode.
        """
        with tempfile.TemporaryDirectory() as tmp:
            orig_runtime = plugin_main.decky.DECKY_PLUGIN_RUNTIME_DIR
            orig_settings = plugin_main.decky.DECKY_PLUGIN_SETTINGS_DIR
            plugin_main.decky.DECKY_PLUGIN_RUNTIME_DIR = str(Path(tmp) / "runtime")
            plugin_main.decky.DECKY_PLUGIN_SETTINGS_DIR = str(Path(tmp) / "settings")
            # Reset any previous class-level attributes
            for attr in ("db", "deployer", "qr_pairing", "nxm_server", "pending_fomods"):
                if hasattr(plugin_main.Plugin, attr):
                    delattr(plugin_main.Plugin, attr)

            try:
                await plugin_main.Plugin._main(plugin_main.Plugin)  # type: ignore[arg-type]
                sess = await plugin_main.Plugin.start_qr_pairing(plugin_main.Plugin)  # type: ignore[arg-type]
                self.assertEqual(len(sess["pin"]), 4)
                self.assertTrue(sess["qr_svg_path"].startswith("M"))
                self.assertGreater(sess["qr_viewbox_size"], 25)
                self.assertGreater(sess["port"], 0)
                stopped = await plugin_main.Plugin.stop_qr_pairing(plugin_main.Plugin)  # type: ignore[arg-type]
                self.assertTrue(stopped["stopped"])
                await plugin_main.Plugin._unload(plugin_main.Plugin)  # type: ignore[arg-type]
            finally:
                plugin_main.decky.DECKY_PLUGIN_RUNTIME_DIR = orig_runtime
                plugin_main.decky.DECKY_PLUGIN_SETTINGS_DIR = orig_settings
                for attr in ("db", "deployer", "qr_pairing", "nxm_server", "pending_fomods"):
                    if hasattr(plugin_main.Plugin, attr):
                        delattr(plugin_main.Plugin, attr)

    async def test_end_to_end_phone_qr_pairing_lifecycle(self) -> None:
        saved_keys: list[str] = []
        completed_events: list[dict[str, Any]] = []

        async def fake_validate_and_save(api_key: str) -> dict[str, Any]:
            if api_key != "VALID_NEXUS_PERSONAL_API_KEY_123456":
                raise ValueError("API Key rejected by Nexus")
            saved_keys.append(api_key)
            return {"user_id": 777, "name": "DeckPlayer", "is_premium": False}

        async def on_complete(user_info: dict[str, Any]) -> None:
            completed_events.append(user_info)

        server = QrPairingServer(
            on_validate_and_save_key=fake_validate_and_save,
            on_pairing_complete=on_complete,
            ttl_seconds=30,
        )
        session = await server.start_session(host_override="127.0.0.1")
        self.assertTrue(server.is_running)
        self.assertEqual(len(session.pin), 4)

        parsed = urlparse(session.url)
        token = parse_qs(parsed.query)["t"][0]
        post_endpoint = f"http://127.0.0.1:{session.port}/a"

        # 1. Invalid token in URL -> HTTP 403
        bad_url = f"http://127.0.0.1:{session.port}/a?t=WRONG_TOKEN"
        with self.assertRaises(urllib.error.HTTPError) as ctx403:
            await asyncio.to_thread(urllib.request.urlopen, bad_url)
        self.assertEqual(ctx403.exception.code, 403)
        ctx403.exception.close()

        # 2. Phone opens valid QR Code -> receives mobile HTML containing the 4-digit PIN
        def fetch_html() -> str:
            with urllib.request.urlopen(session.url, timeout=5) as resp:
                return resp.read().decode("utf-8")

        html_body = await asyncio.to_thread(fetch_html)
        self.assertIn(session.pin, html_body)
        self.assertIn("Personal API Key", html_body)

        # 3. User pastes wrong key -> HTTP 400, but session remains open to retry!
        def post_key(key_value: str) -> tuple[int, dict[str, Any]]:
            req = urllib.request.Request(
                post_endpoint,
                data=json.dumps({"token": token, "api_key": key_value}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=5) as resp:
                    return resp.status, json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as err:
                body = json.loads(err.read().decode("utf-8"))
                err.close()
                return err.code, body

        status_bad, body_bad = await asyncio.to_thread(post_key, "WRONG_API_KEY_00000000")
        self.assertEqual(status_bad, 400)
        self.assertFalse(body_bad["ok"])
        self.assertTrue(server.is_running)

        # 4. User pastes valid key -> HTTP 200, emits event to Steam Deck, and shuts down server!
        status_ok, body_ok = await asyncio.to_thread(
            post_key, "VALID_NEXUS_PERSONAL_API_KEY_123456"
        )
        self.assertEqual(status_ok, 200)
        self.assertTrue(body_ok["ok"])
        self.assertEqual(body_ok["user_name"], "DeckPlayer")
        self.assertFalse(body_ok["is_premium"])
        self.assertEqual(saved_keys, ["VALID_NEXUS_PERSONAL_API_KEY_123456"])
        self.assertEqual(len(completed_events), 1)

        await asyncio.sleep(0.35)
        self.assertFalse(server.is_running)


if __name__ == "__main__":
    unittest.main()
