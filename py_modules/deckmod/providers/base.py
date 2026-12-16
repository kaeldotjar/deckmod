"""
Base ModProvider interface.
Supports Nexus Mods (guided free-account queue + official API) and allows
plugging in 1-click free providers in the future (Thunderstore, GameBanana, Mod.io).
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
        """Returns authenticated user details (e.g. is_premium, name)."""

    @abstractmethod
    def build_free_download_page_url(
        self, domain: str, mod_id: int, file_id: int
    ) -> str:
        """Returns the official web URL for a manual 'Slow Download' click (emits nxm://)."""
