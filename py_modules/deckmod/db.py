"""
SQLite persistence layer for DeckMod.
Tracks:
- Detected games and installation partition (internal SSD vs MicroSD)
- Profiles (including "Vanilla / Safe Online Mode" and original Steam launch options)
- Installed mods, original archive SHA-256 hashes (for Steam Deck Economy Mode), and priority
- Injected hardlink transactions (for atomic rollback without leaving leftover files)
- Pausable free-account download queue (single mods and Nexus Collections)
"""

from __future__ import annotations

from contextlib import contextmanager
import json
import sqlite3
from pathlib import Path
from typing import Any, Iterator


SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS games (
    app_id INTEGER PRIMARY KEY,
    nexus_domain TEXT NOT NULL,
    name TEXT NOT NULL,
    install_path TEXT NOT NULL,
    compatdata_path TEXT,
    staging_path TEXT NOT NULL,
    active_profile_id INTEGER,
    vanilla_mode INTEGER NOT NULL DEFAULT 0,
    original_launch_options TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    app_id INTEGER NOT NULL REFERENCES games(app_id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    is_vanilla INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS mods (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    app_id INTEGER NOT NULL REFERENCES games(app_id) ON DELETE CASCADE,
    provider TEXT NOT NULL DEFAULT 'nexus',
    external_mod_id TEXT,
    external_file_id TEXT,
    name TEXT NOT NULL,
    version TEXT NOT NULL DEFAULT '1.0',
    archive_sha256 TEXT,
    archive_deleted INTEGER NOT NULL DEFAULT 1,
    staging_folder TEXT NOT NULL,
    priority INTEGER NOT NULL DEFAULT 0,
    enabled INTEGER NOT NULL DEFAULT 1,
    dll_overrides_json TEXT NOT NULL DEFAULT '{}',
    installed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS deployed_files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    app_id INTEGER NOT NULL REFERENCES games(app_id) ON DELETE CASCADE,
    mod_id INTEGER NOT NULL REFERENCES mods(id) ON DELETE CASCADE,
    relative_target_path TEXT NOT NULL,
    backed_up_original_path TEXT,
    UNIQUE(app_id, relative_target_path)
);

CREATE TABLE IF NOT EXISTS download_queue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    app_id INTEGER NOT NULL,
    nexus_domain TEXT NOT NULL,
    collection_slug TEXT,
    collection_revision INTEGER,
    mod_id INTEGER NOT NULL,
    file_id INTEGER NOT NULL,
    mod_name TEXT NOT NULL,
    web_download_url TEXT NOT NULL,
    fomod_choices_json TEXT NOT NULL DEFAULT '{}',
    priority_hint INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'awaiting_user_click',
    error_message TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


class DeckModDB:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(SCHEMA_SQL)
            # Default: Steam Deck Economy Mode enabled (deletes .zip/.7z after extraction & verification)
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                ("economy_delete_archives", "true"),
            )

    def get_setting(self, key: str, default: str = "") -> str:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM settings WHERE key = ?", (key,)
            ).fetchone()
            return str(row["value"]) if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )

    def upsert_game(
        self,
        app_id: int,
        nexus_domain: str,
        name: str,
        install_path: str,
        compatdata_path: str | None,
        staging_path: str,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO games (app_id, nexus_domain, name, install_path, compatdata_path, staging_path)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(app_id) DO UPDATE SET
                    install_path = excluded.install_path,
                    compatdata_path = excluded.compatdata_path,
                    staging_path = excluded.staging_path
                """,
                (app_id, nexus_domain, name, install_path, compatdata_path, staging_path),
            )

    def enqueue_guided_download(
        self,
        app_id: int,
        nexus_domain: str,
        mod_id: int,
        file_id: int,
        mod_name: str,
        web_download_url: str,
        collection_slug: str | None = None,
        collection_revision: int | None = None,
        fomod_choices: dict[str, Any] | None = None,
        priority_hint: int = 0,
    ) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO download_queue (
                    app_id, nexus_domain, collection_slug, collection_revision,
                    mod_id, file_id, mod_name, web_download_url,
                    fomod_choices_json, priority_hint, status
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'awaiting_user_click')
                """,
                (
                    app_id,
                    nexus_domain,
                    collection_slug,
                    collection_revision,
                    mod_id,
                    file_id,
                    mod_name,
                    web_download_url,
                    json.dumps(fomod_choices or {}),
                    priority_hint,
                ),
            )
            return int(cur.lastrowid or 0)

    def list_queue(self, app_id: int | None = None) -> list[dict[str, Any]]:
        query = "SELECT * FROM download_queue"
        params: tuple[Any, ...] = ()
        if app_id is not None:
            query += " WHERE app_id = ?"
            params = (app_id,)
        query += " ORDER BY id ASC"
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
            return [dict(r) for r in rows]

    def match_pending_nxm(
        self, nexus_domain: str, mod_id: int, file_id: int
    ) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM download_queue
                WHERE nexus_domain = ? AND mod_id = ? AND file_id = ?
                  AND status IN ('awaiting_user_click', 'failed')
                ORDER BY id ASC LIMIT 1
                """,
                (nexus_domain, mod_id, file_id),
            ).fetchone()
            return dict(row) if row else None

    def update_queue_status(
        self, queue_id: int, status: str, error_message: str | None = None
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE download_queue SET status = ?, error_message = ? WHERE id = ?",
                (status, error_message, queue_id),
            )

    def list_mods(self, app_id: int) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM mods WHERE app_id = ? ORDER BY priority ASC, id ASC",
                (app_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def add_mod(
        self,
        app_id: int,
        name: str,
        version: str,
        staging_folder: str,
        provider: str = "nexus",
        external_mod_id: str | None = None,
        external_file_id: str | None = None,
        archive_sha256: str | None = None,
        archive_deleted: bool = True,
        priority: int | None = None,
        dll_overrides: dict[str, str] | None = None,
    ) -> int:
        with self._connect() as conn:
            if priority is None:
                row = conn.execute(
                    "SELECT COALESCE(MAX(priority), -1) + 1 AS next_p FROM mods WHERE app_id = ?",
                    (app_id,),
                ).fetchone()
                priority = int(row["next_p"]) if row else 0
            cur = conn.execute(
                """
                INSERT INTO mods (
                    app_id, provider, external_mod_id, external_file_id,
                    name, version, archive_sha256, archive_deleted,
                    staging_folder, priority, enabled, dll_overrides_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    app_id,
                    provider,
                    external_mod_id,
                    external_file_id,
                    name,
                    version,
                    archive_sha256,
                    1 if archive_deleted else 0,
                    staging_folder,
                    priority,
                    json.dumps(dll_overrides or {}),
                ),
            )
            return int(cur.lastrowid or 0)

    def set_mod_enabled(self, mod_id: int, enabled: bool) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE mods SET enabled = ? WHERE id = ?",
                (1 if enabled else 0, mod_id),
            )

    def reorder_mod_priority(self, app_id: int, ordered_mod_ids: list[int]) -> None:
        with self._connect() as conn:
            for idx, mod_id in enumerate(ordered_mod_ids):
                conn.execute(
                    "UPDATE mods SET priority = ? WHERE id = ? AND app_id = ?",
                    (idx, mod_id, app_id),
                )

    def set_vanilla_mode(
        self, app_id: int, vanilla_mode: bool, saved_launch_options: str | None = None
    ) -> None:
        with self._connect() as conn:
            if saved_launch_options is not None:
                conn.execute(
                    "UPDATE games SET vanilla_mode = ?, original_launch_options = ? WHERE app_id = ?",
                    (1 if vanilla_mode else 0, saved_launch_options, app_id),
                )
            else:
                conn.execute(
                    "UPDATE games SET vanilla_mode = ? WHERE app_id = ?",
                    (1 if vanilla_mode else 0, app_id),
                )

    def get_game(self, app_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM games WHERE app_id = ?", (app_id,)
            ).fetchone()
            return dict(row) if row else None

    def replace_deployed_files(
        self, app_id: int, entries: list[tuple[int, str, str | None]]
    ) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM deployed_files WHERE app_id = ?", (app_id,))
            conn.executemany(
                """
                INSERT INTO deployed_files (app_id, mod_id, relative_target_path, backed_up_original_path)
                VALUES (?, ?, ?, ?)
                """,
                [(app_id, mod_id, rel_path, backup) for mod_id, rel_path, backup in entries],
            )

    def get_deployed_files(self, app_id: int) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM deployed_files WHERE app_id = ?", (app_id,)
            ).fetchall()
            return [dict(r) for r in rows]
