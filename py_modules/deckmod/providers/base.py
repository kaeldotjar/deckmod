"""
Interface base ModProvider.
Permite suportar Nexus Mods (com fila assistida para conta gratuita + API oficial)
e plugar fontes 100% gratuitas de 1-clique no futuro (Thunderstore, GameBanana, Mod.io).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class QueuedModItem:
    provider: str
    domain: str
    mod_id: int
    file_id: int
    name: str
    version: str
    requires_browser_click: bool
    browser_url: str | None = None
    direct_download_url: str | None = None
    fomod_choices: dict[str, Any] | None = None
    priority_hint: int = 0


class ModProvider(ABC):
    provider_id: str

    @abstractmethod
    async def validate_credentials(self) -> dict[str, Any]:
        """Retorna dados do usuario logado (ex: is_premium, name)."""

    @abstractmethod
    def build_free_download_page_url(
        self, domain: str, mod_id: int, file_id: int
    ) -> str:
        """Retorna a URL oficial para clique manual em 'Slow Download' (gera nxm://)."""
