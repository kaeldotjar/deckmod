"""
Main Python backend entrypoint for Decky Loader (DeckMod).
Exposes async RPC methods called by the React frontend (@decky/api) and emits
real-time events whenever an nxm:// link is captured on SteamOS.
"""

from __future__ import annotations

import asyncio
import base64
import json
import mimetypes
import shutil
import sys
from pathlib import Path
from typing import Any

PLUGIN_DIR = Path(__file__).resolve().parent
PY_MODULES_DIR = PLUGIN_DIR / "py_modules"
if str(PY_MODULES_DIR) not in sys.path:
    sys.path.insert(0, str(PY_MODULES_DIR))

try:
    import decky  # type: ignore[import-not-found]
except ImportError:
    # Fallback for local tests outside Steam Deck
    class _DeckyStub:
        DECKY_PLUGIN_SETTINGS_DIR = str(Path.home() / ".config" / "deckmod")
        DECKY_PLUGIN_RUNTIME_DIR = str(Path.home() / ".local" / "share" / "deckmod")
        DECKY_PLUGIN_DIR = str(PLUGIN_DIR)

        class logger:
            @staticmethod
            def info(msg: str) -> None:
                print(f"[INFO] {msg}")

            @staticmethod
            def error(msg: str) -> None:
                print(f"[ERROR] {msg}")

        @staticmethod
        async def emit(event: str, *args: Any) -> None:
            print(f"[EVENT {event}] {args}")

    decky = _DeckyStub()  # type: ignore[assignment]

from dataclasses import asdict

from deckmod.db import DeckModDB
from deckmod.deployer import HardlinkDeployer, resolve_same_partition_staging
from deckmod.fomod import apply_fomod_choices, find_fomod_config_xml, parse_fomod
from deckmod.games.registry import GameDefinition, load_game_registry
from deckmod.http_ssl import download_https_file, fetch_nexus_image_data_uri
from deckmod.loot_sorter import sort_plugins_for_game
from deckmod.nxm_ipc import NxmSocketServer, ParsedNxmUri, register_steamos_nxm_handler
from deckmod.proton import build_proton_launch_options, detect_installed_games
from deckmod.providers.nexus import NexusModsProvider, extract_and_apply_economy_mode
from deckmod.qr_auth import QrPairingServer


class Plugin:
    db: DeckModDB
    deployer: HardlinkDeployer
    nxm_server: NxmSocketServer
    qr_pairing: QrPairingServer
    pending_fomods: dict[str, dict[str, Any]]

    def _ensure_state(self) -> None:
        """
        Ensures core state is initialized whether Decky Loader passes the uninstantiated
        `Plugin` class as `self` (`Plugin.method(Plugin, ...)`) or a test instantiates `Plugin()`.
        """
        if getattr(self, "db", None) is None:
            runtime_dir = Path(decky.DECKY_PLUGIN_RUNTIME_DIR)
            settings_dir = Path(decky.DECKY_PLUGIN_SETTINGS_DIR)
            runtime_dir.mkdir(parents=True, exist_ok=True)
            settings_dir.mkdir(parents=True, exist_ok=True)
            self.db = DeckModDB(runtime_dir / "deckmod.sqlite3")

        if getattr(self, "deployer", None) is None:
            self.deployer = HardlinkDeployer(self.db)

        if getattr(self, "pending_fomods", None) is None:
            self.pending_fomods = {}

        if getattr(self, "qr_pairing", None) is None:
            self.qr_pairing = QrPairingServer(
                on_validate_and_save_key=lambda key: Plugin.save_nexus_api_key(self, key),
                on_pairing_complete=lambda info: Plugin._on_qr_auth_completed(self, info),
            )

    async def _main(self) -> None:
        Plugin._ensure_state(self)

        try:
            handler_script = Path(decky.DECKY_PLUGIN_DIR) / "scripts" / "nxm_handler.py"
            register_steamos_nxm_handler(handler_script)
        except Exception as exc:  # noqa: BLE001
            decky.logger.error(f"Non-fatal warning registering nxm:// handler: {exc}")

        try:
            self.nxm_server = NxmSocketServer(
                lambda nxm: Plugin._on_nxm_link_captured(self, nxm)
            )
            await self.nxm_server.start()
        except Exception as exc:  # noqa: BLE001
            decky.logger.error(f"Non-fatal warning starting NXM Unix socket server: {exc}")

        decky.logger.info("DeckMod started successfully and listening for nxm:// links")

    async def _unload(self) -> None:
        if getattr(self, "qr_pairing", None) is not None:
            await self.qr_pairing.stop()
        if getattr(self, "nxm_server", None) is not None:
            await self.nxm_server.stop()

    # -------------------- Settings & Nexus Account --------------------

    async def start_qr_pairing(self) -> dict[str, Any]:
        Plugin._ensure_state(self)
        session = await self.qr_pairing.start_session()
        return asdict(session)

    async def stop_qr_pairing(self) -> dict[str, bool]:
        if getattr(self, "qr_pairing", None) is not None:
            await self.qr_pairing.stop()
        return {"stopped": True}

    async def _on_qr_auth_completed(self, user_info: dict[str, Any]) -> None:
        await decky.emit("auth_completed", user_info)

    async def save_nexus_api_key(self, api_key: str) -> dict[str, Any]:
        Plugin._ensure_state(self)
        provider = NexusModsProvider(api_key.strip())
        user_info = await provider.validate_credentials()
        self.db.set_setting("nexus_api_key", api_key.strip())
        self.db.set_setting("nexus_user_name", str(user_info.get("name") or ""))
        self.db.set_setting("nexus_is_premium", "true" if user_info.get("is_premium") else "false")
        return user_info

    async def get_status(self) -> dict[str, Any]:
        Plugin._ensure_state(self)
        return {
            "has_api_key": bool(self.db.get_setting("nexus_api_key")),
            "user_name": self.db.get_setting("nexus_user_name"),
            "is_premium": self.db.get_setting("nexus_is_premium") == "true",
            "economy_delete_archives": self.db.get_setting("economy_delete_archives", "true") == "true",
        }

    # -------------------- Game Detection (SSD + MicroSD) --------------------

    def _resolve_game_def(self, app_id: int, game_row: dict[str, Any]) -> GameDefinition:
        registry = load_game_registry(Path(decky.DECKY_PLUGIN_SETTINGS_DIR) / "games")
        if app_id in registry:
            return registry[app_id]

        # Common Proton DLL proxy loaders (BepInEx, MelonLoader, UE4SS, REFramework, ReShade)
        common_proton_dlls = {
            "winhttp": "n,b",
            "version": "n,b",
            "dinput8": "n,b",
            "dxgi": "n,b",
            "dwmapi": "n,b",
            "xinput1_3": "n,b",
        }
        return GameDefinition(
            app_id=app_id,
            nexus_domain=str(game_row["nexus_domain"]),
            name=str(game_row["name"]),
            steam_folder_name=Path(str(game_row["install_path"])).name,
            known_dll_overrides=common_proton_dlls,
        )

    async def scan_games(self) -> list[dict[str, Any]]:
        Plugin._ensure_state(self)
        registry = load_game_registry(Path(decky.DECKY_PLUGIN_SETTINGS_DIR) / "games")

        title_map: dict[str, str] = {}
        cached_map_raw = self.db.get_setting("nexus_games_title_map_json", "")
        if cached_map_raw:
            try:
                title_map = json.loads(cached_map_raw)
            except json.JSONDecodeError:
                title_map = {}
        elif self.db.get_setting("nexus_api_key"):
            try:
                provider = NexusModsProvider(self.db.get_setting("nexus_api_key"))
                title_map = await asyncio.to_thread(provider.fetch_games_title_map)
                if title_map:
                    self.db.set_setting("nexus_games_title_map_json", json.dumps(title_map))
            except Exception as exc:  # noqa: BLE001
                decky.logger.error(f"Non-fatal warning fetching Nexus games list: {exc}")

        found = detect_installed_games(registry, nexus_title_to_domain=title_map or None)
        for g in found:
            install_path = Path(str(g["install_path"]))
            staging_path = resolve_same_partition_staging(install_path, int(g["app_id"]))
            self.db.upsert_game(
                app_id=int(g["app_id"]),
                nexus_domain=str(g["nexus_domain"]),
                name=str(g["name"]),
                install_path=str(install_path),
                compatdata_path=str(g["compatdata_path"]) if g["compatdata_path"] else None,
                staging_path=str(staging_path),
            )
            db_game = self.db.get_game(int(g["app_id"])) or {}
            g["vanilla_mode"] = bool(db_game.get("vanilla_mode", 0))
            g["staging_path"] = str(staging_path)
        return found

    # -------------------- In-Plugin Mod & Collection Search --------------------

    async def search_nexus_mods(
        self,
        domain_name: str,
        query_text: str = "",
        sort_by: str = "endorsements",
        count: int = 15,
        offset: int = 0,
    ) -> dict[str, Any]:
        Plugin._ensure_state(self)
        provider = NexusModsProvider(self.db.get_setting("nexus_api_key"))
        return await asyncio.to_thread(
            provider.search_mods, domain_name, query_text, sort_by, count, offset
        )

    async def get_nexus_mod_details(
        self, domain_name: str, mod_id: int
    ) -> dict[str, Any] | None:
        Plugin._ensure_state(self)
        provider = NexusModsProvider(self.db.get_setting("nexus_api_key"))
        return await asyncio.to_thread(provider.get_mod_details, domain_name, mod_id)

    async def get_nexus_mod_files(
        self, domain_name: str, mod_id: int
    ) -> list[dict[str, Any]]:
        Plugin._ensure_state(self)
        provider = NexusModsProvider(self.db.get_setting("nexus_api_key"))
        return await asyncio.to_thread(provider.list_mod_files, domain_name, mod_id)

    async def search_nexus_collections(
        self, domain_name: str, query_text: str = "", count: int = 10, offset: int = 0
    ) -> dict[str, Any]:
        Plugin._ensure_state(self)
        provider = NexusModsProvider(self.db.get_setting("nexus_api_key"))
        return await asyncio.to_thread(
            provider.search_collections, domain_name, query_text, count, offset
        )

    async def get_nexus_thumbnail_data_uri(self, image_url: str) -> str | None:
        return await asyncio.to_thread(fetch_nexus_image_data_uri, image_url)

    # -------------------- Free Queue & Nexus Collections --------------------

    async def enqueue_collection(
        self, app_id: int, domain_name: str, collection_slug: str, revision: int | None = None
    ) -> dict[str, Any]:
        Plugin._ensure_state(self)
        api_key = self.db.get_setting("nexus_api_key")
        if not api_key:
            raise RuntimeError("Configure your Nexus Mods API key before downloading Collections.")

        provider = NexusModsProvider(api_key)
        items = await asyncio.to_thread(
            provider.fetch_collection_items, domain_name, collection_slug, revision
        )
        for item in items:
            self.db.enqueue_guided_download(
                app_id=app_id,
                nexus_domain=item.domain,
                mod_id=item.mod_id,
                file_id=item.file_id,
                mod_name=item.name,
                web_download_url=item.browser_url or "",
                collection_slug=collection_slug,
                collection_revision=revision,
                fomod_choices=item.fomod_choices,
                priority_hint=item.priority_hint,
            )
        return {"queued_count": len(items), "collection_slug": collection_slug}

    async def enqueue_single_mod(
        self, app_id: int, domain_name: str, mod_id: int, file_id: int, mod_name: str
    ) -> dict[str, Any]:
        Plugin._ensure_state(self)
        provider = NexusModsProvider(self.db.get_setting("nexus_api_key"))
        url = provider.build_free_download_page_url(domain_name, mod_id, file_id)
        queue_id = self.db.enqueue_guided_download(
            app_id=app_id,
            nexus_domain=domain_name,
            mod_id=mod_id,
            file_id=file_id,
            mod_name=mod_name,
            web_download_url=url,
        )
        return {"queue_id": queue_id, "web_download_url": url}

    async def get_download_queue(self, app_id: int | None = None) -> list[dict[str, Any]]:
        Plugin._ensure_state(self)
        return self.db.list_queue(app_id)

    async def _on_nxm_link_captured(self, nxm: ParsedNxmUri) -> None:
        """
        Triggered automatically when the user clicks 'Slow Download' in
        Steam's built-in browser.
        """
        await decky.emit("nxm_captured", {"domain": nxm.nexus_domain, "mod_id": nxm.mod_id, "file_id": nxm.file_id})
        asyncio.create_task(Plugin._download_and_install_nxm(self, nxm))

    async def _download_and_install_nxm(self, nxm: ParsedNxmUri) -> None:
        Plugin._ensure_state(self)
        api_key = self.db.get_setting("nexus_api_key")
        provider = NexusModsProvider(api_key)
        matched = self.db.match_pending_nxm(nxm.nexus_domain, nxm.mod_id, nxm.file_id)
        queue_id = int(matched["id"]) if matched else None

        try:
            if queue_id:
                self.db.update_queue_status(queue_id, "downloading")
                await decky.emit("queue_updated", {"queue_id": queue_id, "status": "downloading"})

            cdn_url = await asyncio.to_thread(provider.resolve_download_url_from_nxm, nxm)
            registry = load_game_registry(Path(decky.DECKY_PLUGIN_SETTINGS_DIR) / "games")
            if matched:
                app_id = int(matched["app_id"])
            else:
                # Match against any game already detected in SQLite or built-in registry
                app_id = next(
                    (g.app_id for g in registry.values() if g.nexus_domain == nxm.nexus_domain),
                    0,
                )
                if app_id == 0:
                    all_scanned = await Plugin.scan_games(self)
                    app_id = next(
                        (int(g["app_id"]) for g in all_scanned if g["nexus_domain"] == nxm.nexus_domain),
                        0,
                    )
            game_row = self.db.get_game(app_id)
            if not game_row:
                raise RuntimeError(f"Game for domain '{nxm.nexus_domain}' is not configured.")

            staging_base = Path(game_row["staging_path"])
            dl_dir = staging_base / "_downloads"
            dl_dir.mkdir(parents=True, exist_ok=True)
            archive_file = dl_dir / f"{nxm.mod_id}_{nxm.file_id}.7z"

            await asyncio.to_thread(download_https_file, cdn_url, archive_file)

            raw_extract_dir = staging_base / f"mod_{nxm.mod_id}_{nxm.file_id}"
            economy_mode = self.db.get_setting("economy_delete_archives", "true") == "true"
            bundled_7zz = Path(decky.DECKY_PLUGIN_DIR) / "bin" / "7zz"

            digest = await asyncio.to_thread(
                extract_and_apply_economy_mode,
                archive_file,
                raw_extract_dir,
                economy_mode,
                bundled_7zz,
            )

            # Check whether the archive contains a FOMOD installer
            mod_name = str(matched["mod_name"]) if matched else f"Nexus Mod #{nxm.mod_id}"
            fomod_xml = find_fomod_config_xml(raw_extract_dir)
            if fomod_xml:
                preselected = json.loads(matched.get("fomod_choices_json") or "{}") if matched else {}
                cfg = parse_fomod(fomod_xml)
                if preselected or not cfg.steps:
                    final_dir = staging_base / f"fomod_{nxm.mod_id}_{nxm.file_id}"
                    await asyncio.to_thread(apply_fomod_choices, raw_extract_dir, cfg, preselected, final_dir)
                    shutil.rmtree(raw_extract_dir, ignore_errors=True)
                    raw_extract_dir = final_dir
                else:
                    # Hold final registration and open the interactive controller FOMOD Wizard!
                    session_id = f"{nxm.mod_id}_{nxm.file_id}"
                    session_payload = {
                        "session_id": session_id,
                        "app_id": app_id,
                        "queue_id": queue_id,
                        "mod_id": nxm.mod_id,
                        "file_id": nxm.file_id,
                        "mod_name": mod_name,
                        "extracted_path": str(raw_extract_dir),
                        "staging_base": str(staging_base),
                        "archive_sha256": digest,
                        "economy_mode": economy_mode,
                        "config": cfg.to_dict(),
                    }
                    self.pending_fomods[session_id] = session_payload
                    await decky.emit("fomod_required", session_payload)
                    return

            self.db.add_mod(
                app_id=app_id,
                name=mod_name,
                version="1.0",
                staging_folder=str(raw_extract_dir),
                external_mod_id=str(nxm.mod_id),
                external_file_id=str(nxm.file_id),
                archive_sha256=digest,
                archive_deleted=economy_mode,
            )

            if queue_id:
                self.db.update_queue_status(queue_id, "installed")
            await Plugin.deploy_game_mods(self, app_id)
            await decky.emit("queue_updated", {"queue_id": queue_id, "status": "installed"})
        except Exception as exc:  # noqa: BLE001
            decky.logger.error(f"Failed to process NXM link: {exc}")
            if queue_id:
                self.db.update_queue_status(queue_id, "failed", str(exc))
            await decky.emit("queue_updated", {"queue_id": queue_id, "status": "failed", "error": str(exc)})

    # -------------------- Mods, Deployment, Priority & Vanilla Mode --------------------

    async def get_mods(self, app_id: int) -> list[dict[str, Any]]:
        Plugin._ensure_state(self)
        return self.db.list_mods(app_id)

    async def toggle_mod(self, app_id: int, mod_id: int, enabled: bool) -> dict[str, Any]:
        Plugin._ensure_state(self)
        self.db.set_mod_enabled(mod_id, enabled)
        return await Plugin.deploy_game_mods(self, app_id)

    async def update_mod_priority(self, app_id: int, ordered_mod_ids: list[int]) -> dict[str, Any]:
        Plugin._ensure_state(self)
        self.db.reorder_mod_priority(app_id, ordered_mod_ids)
        return await Plugin.deploy_game_mods(self, app_id)

    async def set_vanilla_online_mode(
        self, app_id: int, vanilla_enabled: bool, current_launch_options: str = ""
    ) -> dict[str, Any]:
        """
        Instantly toggles between the Modded profile and 'Vanilla / Safe Online Mode':
        removes all hardlinks from the game directory, restores original files, and
        returns clean Launch Options for the frontend to apply via SteamClient.
        """
        Plugin._ensure_state(self)
        game_row = self.db.get_game(app_id)
        if not game_row:
            raise RuntimeError("Game not found in database.")

        game_def = Plugin._resolve_game_def(self, app_id, game_row)
        install_path = Path(game_row["install_path"])
        target_root = (
            install_path / game_def.mod_root_relpath
            if game_def.mod_root_relpath
            else install_path
        )

        if vanilla_enabled:
            self.db.set_vanilla_mode(app_id, True, saved_launch_options=current_launch_options)
            removed = await asyncio.to_thread(self.deployer.purge_deployment, app_id, target_root)
            clean_launch = build_proton_launch_options(current_launch_options, game_def, [], install_path)
            return {
                "vanilla_mode": True,
                "removed_hardlinks": removed,
                "recommended_launch_options": clean_launch,
            }

        self.db.set_vanilla_mode(app_id, False)
        return await Plugin.deploy_game_mods(
            self, app_id, base_launch_options=game_row.get("original_launch_options", "")
        )

    async def deploy_game_mods(
        self, app_id: int, base_launch_options: str = ""
    ) -> dict[str, Any]:
        Plugin._ensure_state(self)
        game_row = self.db.get_game(app_id)
        if not game_row:
            raise RuntimeError("Game not found.")

        game_def = Plugin._resolve_game_def(self, app_id, game_row)
        install_path = Path(game_row["install_path"])
        target_root = (
            install_path / game_def.mod_root_relpath
            if game_def.mod_root_relpath
            else install_path
        )
        staging_base = Path(game_row["staging_path"])

        result = await asyncio.to_thread(
            self.deployer.deploy_profile,
            app_id,
            target_root,
            staging_base,
            game_def.known_dll_overrides.keys(),
            game_def.uses_cryengine_mod_order,
        )
        launch_opts = build_proton_launch_options(
            base_launch_options,
            game_def,
            result.get("active_dlls", []),  # type: ignore[arg-type]
            install_path,
        )
        result["recommended_launch_options"] = launch_opts
        return result

    # -------------------- Interactive FOMOD Wizard & LOOT --------------------

    async def get_pending_fomods(self) -> list[dict[str, Any]]:
        Plugin._ensure_state(self)
        return list(self.pending_fomods.values())

    async def get_fomod_image_data_uri(self, session_id: str, image_rel_path: str) -> str | None:
        Plugin._ensure_state(self)
        sess = self.pending_fomods.get(session_id)
        if not sess or not image_rel_path:
            return None

        root = Path(sess["extracted_path"]).resolve()
        # Safe case-insensitive lookup without escaping the extracted directory
        current = root
        for part in Path(image_rel_path.replace("\\", "/")).parts:
            if part in ("..", ".") or not current.is_dir():
                return None
            found = next(
                (c for c in current.iterdir() if c.name.lower() == part.lower()),
                None,
            )
            if found is None:
                return None
            current = found

        if not current.is_file() or root not in current.resolve().parents:
            return None

        mime, _ = mimetypes.guess_type(current.name)
        encoded = base64.b64encode(current.read_bytes()).decode("ascii")
        return f"data:{mime or 'image/png'};base64,{encoded}"

    async def complete_fomod_install(
        self, session_id: str, selected_options: dict[str, dict[str, list[str]]]
    ) -> dict[str, Any]:
        Plugin._ensure_state(self)
        sess = self.pending_fomods.pop(session_id, None)
        if not sess:
            raise RuntimeError("FOMOD session not found or already completed.")

        raw_dir = Path(sess["extracted_path"])
        fomod_xml = find_fomod_config_xml(raw_dir)
        if not fomod_xml:
            raise RuntimeError("ModuleConfig.xml not found in temporary folder.")

        cfg = parse_fomod(fomod_xml)
        final_dir = Path(sess["staging_base"]) / f"fomod_{sess['mod_id']}_{sess['file_id']}"
        copied_files = await asyncio.to_thread(
            apply_fomod_choices, raw_dir, cfg, selected_options, final_dir
        )
        shutil.rmtree(raw_dir, ignore_errors=True)

        app_id = int(sess["app_id"])
        self.db.add_mod(
            app_id=app_id,
            name=str(sess["mod_name"]),
            version="1.0",
            staging_folder=str(final_dir),
            external_mod_id=str(sess["mod_id"]),
            external_file_id=str(sess["file_id"]),
            archive_sha256=sess.get("archive_sha256"),
            archive_deleted=bool(sess.get("economy_mode", True)),
        )

        queue_id = sess.get("queue_id")
        if queue_id:
            self.db.update_queue_status(int(queue_id), "installed")

        deploy_res = await Plugin.deploy_game_mods(self, app_id)
        await decky.emit("queue_updated", {"queue_id": queue_id, "status": "installed"})
        return {"copied_files": copied_files, "deploy": deploy_res}

    async def cancel_fomod_install(self, session_id: str) -> dict[str, bool]:
        Plugin._ensure_state(self)
        sess = self.pending_fomods.pop(session_id, None)
        if sess:
            shutil.rmtree(Path(sess["extracted_path"]), ignore_errors=True)
            if sess.get("queue_id"):
                self.db.update_queue_status(int(sess["queue_id"]), "failed", "FOMOD cancelled by user")
            await decky.emit("queue_updated", {"queue_id": sess.get("queue_id"), "status": "failed"})
        return {"cancelled": True}

    async def sort_load_order(self, app_id: int) -> dict[str, Any]:
        Plugin._ensure_state(self)
        game_row = self.db.get_game(app_id)
        if not game_row:
            raise RuntimeError("Game is not configured.")

        game_def = Plugin._resolve_game_def(self, app_id, game_row)
        if not game_def.uses_bethesda_load_order:
            return {"supported": False, "sorted_plugins": [], "missing_masters": {}}

        install_path = Path(game_row["install_path"])
        data_dir = install_path / game_def.mod_root_relpath if game_def.mod_root_relpath else install_path
        compatdata = Path(game_row["compatdata_path"]) if game_row.get("compatdata_path") else None

        res = await asyncio.to_thread(
            sort_plugins_for_game,
            app_id,
            data_dir,
            compatdata,
            game_def.plugins_txt_appdata_relpath,
        )
        res["supported"] = True
        return res
