from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "py_modules"))

from deckmod.db import DeckModDB
from deckmod.deployer import HardlinkDeployer, resolve_same_partition_staging
from deckmod.fomod import apply_fomod_choices, find_fomod_config_xml, parse_fomod
from deckmod.games.registry import BUILTIN_GAMES
from deckmod.http_ssl import fetch_nexus_image_data_uri
from deckmod.nxm_ipc import parse_nxm_uri
from deckmod.proton import build_proton_launch_options, detect_installed_games, normalize_game_title
from deckmod.providers.nexus import clean_nexus_description


class DeckModCoreTests(unittest.TestCase):
    def test_parse_free_account_nxm_uri(self) -> None:
        uri = "nxm://skyrimspecialedition/mods/12604/files/35407?key=tok123&expires=1890000000&user_id=42"
        parsed = parse_nxm_uri(uri)
        self.assertEqual(parsed.nexus_domain, "skyrimspecialedition")
        self.assertEqual(parsed.mod_id, 12604)
        self.assertEqual(parsed.file_id, 35407)
        self.assertEqual(parsed.key, "tok123")
        self.assertEqual(parsed.expires, 1890000000)
        self.assertEqual(parsed.user_id, 42)

    def test_hardlink_deploy_case_folding_priority_and_vanilla_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "steamapps"
            game_dir = base / "common" / "Cyberpunk 2077"
            (game_dir / "Archive" / "PC").mkdir(parents=True)
            vanilla_file = game_dir / "Archive" / "PC" / "base.archive"
            vanilla_file.write_text("VANILLA_CONTENT", encoding="utf-8")

            staging = resolve_same_partition_staging(game_dir, 1091500)
            db = DeckModDB(base / "deckmod.sqlite3")
            db.upsert_game(1091500, "cyberpunk2077", "Cyberpunk 2077", str(game_dir), None, str(staging))

            # Mod 1 (lower priority) uses lowercase 'archive/pc' and overwrites base.archive
            mod1_dir = staging / "mod_1"
            (mod1_dir / "archive" / "pc").mkdir(parents=True)
            (mod1_dir / "archive" / "pc" / "base.archive").write_text("MOD_1", encoding="utf-8")
            (mod1_dir / "archive" / "pc" / "extra.archive").write_text("EXTRA_1", encoding="utf-8")

            # Mod 2 (higher priority) wins the conflict on extra.archive and injects winmm.dll
            mod2_dir = staging / "mod_2"
            (mod2_dir / "archive" / "pc").mkdir(parents=True)
            (mod2_dir / "archive" / "pc" / "extra.archive").write_text("EXTRA_2_WINNER", encoding="utf-8")
            (mod2_dir / "bin" / "x64").mkdir(parents=True)
            (mod2_dir / "bin" / "x64" / "winmm.dll").write_text("DLL_BIN", encoding="utf-8")

            db.add_mod(1091500, "Texture Pack", "1.0", str(mod1_dir), priority=0)
            db.add_mod(1091500, "RED4ext + Tweak", "2.0", str(mod2_dir), priority=1)

            deployer = HardlinkDeployer(db)
            cp_def = BUILTIN_GAMES[1091500]
            res = deployer.deploy_profile(1091500, game_dir, staging, cp_def.known_dll_overrides.keys())

            self.assertEqual(res["deployed_files"], 3)
            self.assertEqual(res["active_dlls"], ["winmm"])
            self.assertEqual(vanilla_file.read_text(encoding="utf-8"), "MOD_1")
            # Must reuse existing 'Archive/PC' directory instead of creating lowercase 'archive/pc'
            self.assertEqual(
                (game_dir / "Archive" / "PC" / "extra.archive").read_text(encoding="utf-8"),
                "EXTRA_2_WINNER",
            )

            launch_opts = build_proton_launch_options("mangohud %command%", cp_def, ["winmm"], game_dir)
            self.assertEqual(launch_opts, 'WINEDLLOVERRIDES="winmm=n,b" mangohud %command%')

            # Enable Vanilla / Safe Online Mode -> restores original file and removes mods
            deployer.purge_deployment(1091500, game_dir)
            self.assertEqual(vanilla_file.read_text(encoding="utf-8"), "VANILLA_CONTENT")
            self.assertFalse((game_dir / "Archive" / "PC" / "extra.archive").exists())
            self.assertFalse((game_dir / "bin").exists())

    def test_fomod_parser_and_collection_auto_choices(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "extracted"
            (pkg / "FOMOD").mkdir(parents=True)
            (pkg / "core").mkdir()
            (pkg / "opt_2k").mkdir()
            (pkg / "core" / "main.esp").write_text("ESP", encoding="utf-8")
            (pkg / "opt_2k" / "tex.dds").write_text("2K_DECK", encoding="utf-8")

            xml_content = """<?xml version="1.0" encoding="UTF-8"?>
            <config>
              <moduleName>Deck Optimized Mod</moduleName>
              <requiredInstallFiles>
                <file source="core\\main.esp" destination="main.esp" />
              </requiredInstallFiles>
              <installSteps>
                <installStep name="Quality">
                  <optionalFileGroups>
                    <group name="Textures" type="SelectExactlyOne">
                      <plugins>
                        <plugin name="2K Steam Deck">
                          <description>Ideal for 800p</description>
                          <files>
                            <folder source="opt_2k" destination="textures" />
                          </files>
                          <typeDescriptor><type name="Recommended"/></typeDescriptor>
                        </plugin>
                      </plugins>
                    </group>
                  </optionalFileGroups>
                </installStep>
              </installSteps>
            </config>
            """
            (pkg / "FOMOD" / "ModuleConfig.xml").write_text(xml_content, encoding="utf-8")

            found_xml = find_fomod_config_xml(pkg)
            self.assertIsNotNone(found_xml)
            cfg = parse_fomod(found_xml)  # type: ignore[arg-type]
            self.assertEqual(cfg.module_name, "Deck Optimized Mod")

            out_dir = Path(tmp) / "final_staging"
            copied = apply_fomod_choices(
                pkg,
                cfg,
                {"Quality": {"Textures": ["2K Steam Deck"]}},
                out_dir,
            )
            self.assertEqual(copied, 2)
            self.assertTrue((out_dir / "main.esp").exists())
            self.assertTrue((out_dir / "textures" / "tex.dds").exists())

    def test_auto_discover_steam_games_from_appmanifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            steam_root = Path(tmp) / "Steam"
            steamapps = steam_root / "steamapps"
            (steamapps / "common" / "Dragon's Dogma 2").mkdir(parents=True)
            (steamapps / "appmanifest_2054970.acf").write_text(
                '"AppState"\n{\n  "appid" "2054970"\n  "name" "Dragon\'s Dogma 2"\n  "installdir" "Dragon\'s Dogma 2"\n}\n',
                encoding="utf-8",
            )
            title_map = {normalize_game_title("Dragon's Dogma 2"): "dragonsdogma2"}
            found = detect_installed_games(BUILTIN_GAMES, steam_root=steam_root, nexus_title_to_domain=title_map)
            self.assertEqual(len(found), 1)
            self.assertEqual(found[0]["app_id"], 2054970)
            self.assertEqual(found[0]["nexus_domain"], "dragonsdogma2")

    def test_clean_nexus_bbcode_description(self) -> None:
        raw = "[center][img]https://example.com/a.png[/img][/center]<br />[b]Features[/b][list][*]Fast UI[/*][*]Controller support &amp; 800p[/*][/list]"
        cleaned = clean_nexus_description(raw)
        self.assertIn("Features", cleaned)
        self.assertIn("• Fast UI", cleaned)
        self.assertIn("• Controller support & 800p", cleaned)
        self.assertNotIn("https://example.com/a.png", cleaned)

    def test_kcd_cryengine_packaging_variants_and_mod_order_txt(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "steamapps"
            kcd2_dir = base / "common" / "KingdomComeDeliverance2"
            mods_root = kcd2_dir / "mods"
            kcd2_dir.mkdir(parents=True)

            staging = resolve_same_partition_staging(kcd2_dir, 1771300)
            db = DeckModDB(base / "deckmod.sqlite3")
            db.upsert_game(
                1771300,
                "kingdomcomedeliverance2",
                "Kingdom Come: Deliverance II",
                str(kcd2_dir),
                None,
                str(staging),
            )

            # Variant 1: Standard <mod_folder>/mod.manifest + Data/*.pak
            m1 = staging / "m1"
            (m1 / "unlimited_saving_ii" / "Data").mkdir(parents=True)
            (m1 / "unlimited_saving_ii" / "mod.manifest").write_text(
                "<mod><info><name>Unlimited Saving II</name><modid>unlimited_saving_ii</modid></info></mod>",
                encoding="utf-8",
            )
            (m1 / "unlimited_saving_ii" / "Data" / "save.pak").write_text("PAK1", encoding="utf-8")

            # Variant 2: Wrapped inside capital 'Mods/<mod_folder>/...' (would break Linux without stripping!)
            m2 = staging / "m2"
            (m2 / "Mods" / "rich_merchants" / "Data").mkdir(parents=True)
            (m2 / "Mods" / "rich_merchants" / "mod.manifest").write_text("<mod/>", encoding="utf-8")
            (m2 / "Mods" / "rich_merchants" / "Data" / "merchants.pak").write_text("PAK2", encoding="utf-8")

            # Variant 3: Flat archive with mod.manifest + Data/ directly at archive root
            m3 = staging / "m3"
            (m3 / "Data").mkdir(parents=True)
            (m3 / "mod.manifest").write_text("<mod><modid>bow_reticle</modid></mod>", encoding="utf-8")
            (m3 / "Data" / "reticle.pak").write_text("PAK3", encoding="utf-8")

            db.add_mod(1771300, "Unlimited Saving II", "1.0", str(m1), priority=0)
            db.add_mod(1771300, "Rich Merchants", "1.0", str(m2), priority=1)
            db.add_mod(1771300, "Bow Reticle", "1.0", str(m3), priority=2)

            deployer = HardlinkDeployer(db)
            kcd2_def = BUILTIN_GAMES[1771300]
            res = deployer.deploy_profile(
                1771300,
                mods_root,
                staging,
                kcd2_def.known_dll_overrides.keys(),
                cryengine_mod_order=kcd2_def.uses_cryengine_mod_order,
            )

            self.assertEqual(res["deployed_files"], 6)
            self.assertTrue((mods_root / "unlimited_saving_ii" / "Data" / "save.pak").exists())
            self.assertTrue((mods_root / "rich_merchants" / "Data" / "merchants.pak").exists())
            self.assertFalse((mods_root / "Mods").exists())
            self.assertTrue((mods_root / "bow_reticle" / "Data" / "reticle.pak").exists())

            # Verify strict Linux LF mod_order.txt matches priority order
            mod_order_raw = (mods_root / "mod_order.txt").read_bytes()
            self.assertNotIn(b"\r\n", mod_order_raw)
            self.assertEqual(
                mod_order_raw.decode("utf-8"),
                "unlimited_saving_ii\nrich_merchants\nbow_reticle\n",
            )

            # Vanilla mode purges mod_order.txt and all mod folders cleanly
            deployer.purge_deployment(1771300, mods_root)
            self.assertFalse((mods_root / "mod_order.txt").exists())
            self.assertFalse((mods_root / "unlimited_saving_ii").exists())
            self.assertFalse((mods_root / "rich_merchants").exists())
            self.assertFalse((mods_root / "bow_reticle").exists())

    def test_thumbnail_proxy_domain_allowlist(self) -> None:
        # Must reject non-HTTPS and non-Nexus domains
        self.assertIsNone(fetch_nexus_image_data_uri("http://staticdelivery.nexusmods.com/a.png"))
        self.assertIsNone(fetch_nexus_image_data_uri("https://evil.example.com/a.png"))
        self.assertIsNone(fetch_nexus_image_data_uri(""))


if __name__ == "__main__":
    unittest.main()
