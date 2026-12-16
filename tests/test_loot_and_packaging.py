from __future__ import annotations

import shutil
import struct
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR))
sys.path.insert(0, str(ROOT_DIR / "py_modules"))
sys.path.insert(0, str(ROOT_DIR / "scripts"))

import main as plugin_main
from deckmod.db import DeckModDB
from deckmod.deployer import HardlinkDeployer
from deckmod.loot_sorter import sort_plugins_for_game
from package_decky_zip import build_decky_plugin_zip


def _make_tes4_plugin(path: Path, flags: int = 0, masters: list[str] | None = None) -> None:
    subrecords = bytearray()
    # Standard HEDR subrecord (12 bytes)
    subrecords.extend(b"HEDR" + struct.pack("<H", 12) + b"\x00" * 12)
    for m in masters or []:
        raw_m = m.encode("utf-8") + b"\x00"
        subrecords.extend(b"MAST" + struct.pack("<H", len(raw_m)) + raw_m)
        subrecords.extend(b"DATA" + struct.pack("<H", 8) + b"\x00" * 8)

    # 24-byte TES4 record header (Skyrim SE / Fallout 4)
    header = (
        b"TES4"
        + struct.pack("<II", len(subrecords), flags)
        + b"\x00" * 12
    )
    path.write_bytes(header + bytes(subrecords))


class LootFomodAndPackagingTests(unittest.IsolatedAsyncioTestCase):
    def test_tes4_topological_load_order_and_proton_plugins_txt(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "Skyrim Special Edition" / "Data"
            compat_pfx = Path(tmp) / "compatdata" / "489830" / "pfx"
            data_dir.mkdir(parents=True)

            # Create plugins out of alphabetical order, where ZQuest.esp is a master of APatch.esp!
            _make_tes4_plugin(data_dir / "Update.esm", flags=0x01, masters=["Skyrim.esm"])
            _make_tes4_plugin(data_dir / "Skyrim.esm", flags=0x01)
            _make_tes4_plugin(data_dir / "APatch.esp", flags=0x00, masters=["Skyrim.esm", "ZQuest.esp"])
            _make_tes4_plugin(data_dir / "ZQuest.esp", flags=0x00, masters=["Skyrim.esm", "Update.esm"])
            _make_tes4_plugin(data_dir / "DeckUI.esl", flags=0x200, masters=["Skyrim.esm"])
            _make_tes4_plugin(
                data_dir / "BrokenAddon.esp",
                flags=0x00,
                masters=["Skyrim.esm", "MissingFramework.esm"],
            )

            res = sort_plugins_for_game(
                app_id=489830,
                data_dir=data_dir,
                compatdata_pfx_dir=compat_pfx,
                plugins_txt_appdata_relpath="AppData/Local/Skyrim Special Edition/plugins.txt",
            )

            ordered = res["sorted_plugins"]
            assert isinstance(ordered, list)
            # Base masters first in official load order
            self.assertEqual(ordered[0], "Skyrim.esm")
            self.assertEqual(ordered[1], "Update.esm")
            # ESL before regular ESPs
            self.assertLess(ordered.index("DeckUI.esl"), ordered.index("ZQuest.esp"))
            # ZQuest.esp must come before APatch.esp (even though 'A' precedes 'Z' alphabetically!)
            self.assertLess(ordered.index("ZQuest.esp"), ordered.index("APatch.esp"))

            # Detected missing master in BrokenAddon.esp
            self.assertEqual(res["missing_masters"], {"BrokenAddon.esp": ["MissingFramework.esm"]})

            # Verified plugins.txt written inside Proton prefix
            plugins_txt = (
                compat_pfx
                / "drive_c/users/steamuser/AppData/Local/Skyrim Special Edition/plugins.txt"
            )
            self.assertTrue(plugins_txt.exists())
            content = plugins_txt.read_text(encoding="utf-8")
            self.assertIn("*ZQuest.esp\n", content)
            self.assertIn("*APatch.esp\n", content)

    async def test_interactive_fomod_preview_and_completion_rpc(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            game_dir = base / "Skyrim"
            (game_dir / "Data").mkdir(parents=True)
            staging = base / "staging"
            raw_extract = staging / "temp_fomod_99_1"
            (raw_extract / "fomod").mkdir(parents=True)
            (raw_extract / "Images").mkdir(parents=True)
            (raw_extract / "opts").mkdir(parents=True)

            # Fake 1x1 PNG + mod asset
            (raw_extract / "Images" / "preview.png").write_bytes(b"\x89PNG\r\n\x1a\nFAKE")
            (raw_extract / "opts" / "ui.swf").write_text("SKYUI_DECK", encoding="utf-8")
            (raw_extract / "fomod" / "ModuleConfig.xml").write_text(
                """<?xml version="1.0" encoding="UTF-8"?>
                <config>
                  <moduleName>Deck HUD</moduleName>
                  <installSteps>
                    <installStep name="Layout">
                      <optionalFileGroups>
                        <group name="Font" type="SelectExactlyOne">
                          <plugins>
                            <plugin name="Large 800p Font">
                              <description>Comfortable reading on Steam Deck</description>
                              <image path="images\\PREVIEW.PNG" />
                              <files><file source="opts\\ui.swf" destination="Interface\\ui.swf" /></files>
                            </plugin>
                          </plugins>
                        </group>
                      </optionalFileGroups>
                    </installStep>
                  </installSteps>
                </config>
                """,
                encoding="utf-8",
            )

            plugin = plugin_main.Plugin()
            plugin.db = DeckModDB(base / "test.sqlite3")
            plugin.deployer = HardlinkDeployer(plugin.db)
            plugin.db.upsert_game(489830, "skyrimspecialedition", "Skyrim SE", str(game_dir), None, str(staging))
            plugin.pending_fomods = {
                "99_1": {
                    "session_id": "99_1",
                    "app_id": 489830,
                    "queue_id": None,
                    "mod_id": 99,
                    "file_id": 1,
                    "mod_name": "Deck HUD",
                    "extracted_path": str(raw_extract),
                    "staging_base": str(staging),
                    "archive_sha256": "abc123",
                    "economy_mode": True,
                    "config": {},
                }
            }

            # Block path traversal attempts
            self.assertIsNone(await plugin.get_fomod_image_data_uri("99_1", "../../etc/passwd"))
            # Resolve image case-insensitively and normalize Windows backslashes
            img_uri = await plugin.get_fomod_image_data_uri("99_1", "images\\PREVIEW.PNG")
            self.assertIsNotNone(img_uri)
            assert img_uri is not None
            self.assertTrue(img_uri.startswith("data:image/png;base64,"))

            # Finish interactive install -> creates hardlink at Data/Interface/ui.swf and cleans up temp dir
            done = await plugin.complete_fomod_install(
                "99_1",
                {"Layout": {"Font": ["Large 800p Font"]}},
            )
            self.assertEqual(done["copied_files"], 1)
            self.assertFalse(raw_extract.exists())
            self.assertTrue((game_dir / "Data" / "Interface" / "ui.swf").exists())

    def test_decky_zip_packager_preserves_linux_executable_bits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            temp_proj = Path(tmp) / "proj"
            shutil.copytree(
                ROOT_DIR,
                temp_proj,
                ignore=shutil.ignore_patterns("out", "__pycache__", "*.pyc", ".git"),
            )
            (temp_proj / "bin").mkdir(exist_ok=True)
            (temp_proj / "bin" / "7zz").write_bytes(b"\x7fELF_FAKE_STATIC_7ZZ")

            zip_path = build_decky_plugin_zip(
                temp_proj,
                output_dir=Path(tmp) / "out",
                allow_placeholder_dist=True,
            )
            self.assertTrue(zip_path.exists())

            with zipfile.ZipFile(zip_path, "r") as zf:
                names = set(zf.namelist())
                self.assertIn("DeckMod/plugin.json", names)
                self.assertIn("DeckMod/main.py", names)
                self.assertIn("DeckMod/dist/index.js", names)
                self.assertIn("DeckMod/scripts/nxm_handler.py", names)
                self.assertIn("DeckMod/bin/7zz", names)

                handler_info = zf.getinfo("DeckMod/scripts/nxm_handler.py")
                sevenz_info = zf.getinfo("DeckMod/bin/7zz")
                main_info = zf.getinfo("DeckMod/main.py")

                self.assertEqual(handler_info.create_system, 3)
                self.assertEqual(handler_info.external_attr >> 16, 0o100755)
                self.assertEqual(sevenz_info.external_attr >> 16, 0o100755)
                self.assertEqual(main_info.external_attr >> 16, 0o100644)


if __name__ == "__main__":
    unittest.main()
