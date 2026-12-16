"""
Ordenador automatico de Load Order (.esm / .esl / .esp) para jogos Bethesda
rodando via Proton no SteamOS.

Como funciona:
1. Tenta usar bindings nativos do `libloot` (se o wheel `loot` estiver presente em
   `py_modules` junto com a masterlist em cache).
2. Possui motor nativo offline que le diretamente o cabecalho binario `TES4` de cada
   plugin em `Data/` (extraindo flags reais de Master `0x01`, Light `0x200` e
   sub-registros `MAST` de dependencias obrigatorias), executa ordenacao topologica
   para evitar crashes (CTD) na abertura do jogo, alerta sobre Masters ausentes e
   grava `plugins.txt` + `loadorder.txt` dentro do prefixo Proton (`compatdata`).
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
import struct


PLUGIN_EXTENSIONS = {".esm", ".esl", ".esp"}

OFFICIAL_BASE_MASTERS: dict[int, list[str]] = {
    489830: [
        "Skyrim.esm",
        "Update.esm",
        "Dawnguard.esm",
        "HearthFires.esm",
        "Dragonborn.esm",
        "ccBGSSSE001-Fish.esm",
        "ccQDRSSE001-SurvivalMode.esl",
        "ccBGSSSE037-Curios.esl",
        "ccBGSSSE025-AdvDSGS.esm",
    ],
    377160: [
        "Fallout4.esm",
        "DLCRobot.esm",
        "DLCworkshop01.esm",
        "DLCCoast.esm",
        "DLCworkshop02.esm",
        "DLCworkshop03.esm",
        "DLCNukaWorld.esm",
    ],
}


@dataclass
class PluginHeaderInfo:
    filename: str
    is_master: bool = False
    is_light: bool = False
    masters: list[str] = field(default_factory=list)


def parse_tes4_plugin_header(plugin_path: Path) -> PluginHeaderInfo:
    """
    Le os primeiros bytes de um arquivo .esm/.esl/.esp (formato TES4 de 24 bytes)
    para identificar flags ESM/ESL e lista de sub-registros MAST.
    """
    ext_lower = plugin_path.suffix.lower()
    info = PluginHeaderInfo(
        filename=plugin_path.name,
        is_master=(ext_lower == ".esm"),
        is_light=(ext_lower == ".esl"),
    )

    try:
        with plugin_path.open("rb") as fh:
            rec_header = fh.read(24)
            if len(rec_header) < 20 or rec_header[:4] != b"TES4":
                return info

            data_size, flags = struct.unpack("<II", rec_header[4:12])
            if flags & 0x00000001:
                info.is_master = True
            if flags & 0x00000200:
                info.is_light = True

            # Skyrim/FO4 usam cabecalho de 24 bytes; Oblivion usa 20 bytes
            first_tag = rec_header[20:24]
            if first_tag.isalpha() and first_tag.isupper():
                sub_Blob = rec_header[20:] + fh.read(max(0, data_size - 4))
            else:
                sub_Blob = fh.read(min(data_size, 65536))

            offset = 0
            blob_len = len(sub_Blob)
            while offset + 6 <= blob_len:
                sub_type = sub_Blob[offset : offset + 4]
                (sub_size,) = struct.unpack("<H", sub_Blob[offset + 4 : offset + 6])
                offset += 6
                sub_data = sub_Blob[offset : offset + sub_size]
                offset += sub_size

                if sub_type == b"MAST" and sub_data:
                    master_name = sub_data.rstrip(b"\x00").decode("utf-8", errors="ignore").strip()
                    if master_name:
                        info.masters.append(master_name)
    except OSError:
        pass

    return info


def sort_plugins_for_game(
    app_id: int,
    data_dir: Path,
    compatdata_pfx_dir: Path | None = None,
    plugins_txt_appdata_relpath: str | None = None,
) -> dict[str, object]:
    """
    Descobre todos os plugins em `data_dir`, ordena via libloot (ou motor topologico
    TES4 embutido) e grava `plugins.txt` e `loadorder.txt` no prefixo do Proton.
    """
    if not data_dir.exists():
        return {"sorted_plugins": [], "missing_masters": {}, "engine": "none"}

    plugin_files = [
        p for p in data_dir.iterdir()
        if p.is_file() and p.suffix.lower() in PLUGIN_EXTENSIONS
    ]
    if not plugin_files:
        return {"sorted_plugins": [], "missing_masters": {}, "engine": "none"}

    headers = {p.name.lower(): parse_tes4_plugin_header(p) for p in plugin_files}
    engine_used = "tes4_topological"
    ordered_names: list[str] | None = _try_libloot_sort(app_id, data_dir, [p.name for p in plugin_files])

    if ordered_names is not None:
        engine_used = "libloot"
    else:
        ordered_names = _topological_tes4_sort(app_id, headers)

    missing_masters: dict[str, list[str]] = {}
    present_lower = set(headers.keys())
    for info in headers.values():
        missing = [m for m in info.masters if m.lower() not in present_lower]
        if missing:
            missing_masters[info.filename] = missing

    written_path: str | None = None
    if compatdata_pfx_dir and plugins_txt_appdata_relpath:
        steamuser_dir = compatdata_pfx_dir / "drive_c" / "users" / "steamuser"
        plugins_txt = steamuser_dir / Path(plugins_txt_appdata_relpath)
        plugins_txt.parent.mkdir(parents=True, exist_ok=True)

        base_set_lower = {m.lower() for m in OFFICIAL_BASE_MASTERS.get(app_id, [])}
        plugins_lines = ["# Gerado automaticamente pelo DeckMod (SteamOS)"]
        for name in ordered_names:
            # Em Skyrim SE / Fallout 4, todos os plugins ativos levam prefixo '*'
            plugins_lines.append(f"*{name}")

        plugins_txt.write_text("\n".join(plugins_lines) + "\n", encoding="utf-8")
        loadorder_txt = plugins_txt.parent / "loadorder.txt"
        loadorder_txt.write_text(
            "\n".join(ordered_names) + "\n",
            encoding="utf-8",
        )
        _ = base_set_lower
        written_path = str(plugins_txt)

    return {
        "sorted_plugins": ordered_names,
        "missing_masters": missing_masters,
        "engine": engine_used,
        "plugins_txt_path": written_path,
    }


def _try_libloot_sort(
    app_id: int, data_dir: Path, plugin_names: list[str]
) -> list[str] | None:
    try:
        import loot  # type: ignore[import-not-found]

        game_type_map = {
            489830: getattr(loot.GameType, "tes5se", None),
            377160: getattr(loot.GameType, "fo4", None),
        }
        gt = game_type_map.get(app_id)
        if gt is None:
            return None
        game = loot.Game(gt, str(data_dir.parent))
        game.load_current_load_order_state()
        return list(game.sort_plugins(plugin_names))
    except Exception:  # noqa: BLE001
        return None


def _topological_tes4_sort(
    app_id: int, headers_by_lower: dict[str, PluginHeaderInfo]
) -> list[str]:
    base_order = {
        name.lower(): idx
        for idx, name in enumerate(OFFICIAL_BASE_MASTERS.get(app_id, []))
    }

    def tier_key(lower_name: str) -> tuple[int, int, str]:
        info = headers_by_lower[lower_name]
        if lower_name in base_order:
            return (0, base_order[lower_name], lower_name)
        if info.is_master and not info.is_light:
            return (1, 0, lower_name)
        if info.is_light and info.filename.lower().endswith(".esl"):
            return (2, 0, lower_name)
        return (3, 0, lower_name)

    dependents: dict[str, list[str]] = {k: [] for k in headers_by_lower}
    in_degree: dict[str, int] = {k: 0 for k in headers_by_lower}

    for key, info in headers_by_lower.items():
        seen_masters: set[str] = set()
        for m in info.masters:
            m_low = m.lower()
            if m_low in headers_by_lower and m_low != key and m_low not in seen_masters:
                seen_masters.add(m_low)
                dependents[m_low].append(key)
                in_degree[key] += 1

    ready = sorted([k for k, deg in in_degree.items() if deg == 0], key=tier_key)
    queue: deque[str] = deque(ready)
    result_keys: list[str] = []

    while queue:
        # Sempre retira o proximo disponivel respeitando tier (Base -> ESM -> ESL -> ESP)
        current = queue.popleft()
        result_keys.append(current)
        newly_ready: list[str] = []
        for dep in dependents[current]:
            in_degree[dep] -= 1
            if in_degree[dep] == 0:
                newly_ready.append(dep)
        if newly_ready:
            combined = sorted(list(queue) + newly_ready, key=tier_key)
            queue = deque(combined)

    # Caso exista algum ciclo anomalo entre plugins, adiciona os restantes ao final
    if len(result_keys) < len(headers_by_lower):
        remaining = sorted(
            [k for k in headers_by_lower if k not in set(result_keys)],
            key=tier_key,
        )
        result_keys.extend(remaining)

    return [headers_by_lower[k].filename for k in result_keys]
