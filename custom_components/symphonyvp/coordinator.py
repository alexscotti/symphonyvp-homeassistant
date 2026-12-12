"""Reads the box's settings and status."""

from __future__ import annotations

import asyncio
from datetime import timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import SymphonyVPClient, SymphonyVPError
from .const import DOMAIN, SCAN_INTERVAL_S

_LOGGER = logging.getLogger(__name__)


class SymphonyVPCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """data = {"settings": /api/settings, "status": /api/status}."""

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: SymphonyVPClient,
        info: dict,
        schema: dict,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=SCAN_INTERVAL_S),
        )
        self.client = client
        self.info = info
        self.schema = schema

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            settings, status = await asyncio.gather(self.client.settings(), self.client.status())
        except SymphonyVPError as err:
            raise UpdateFailed(str(err)) from err
        return {"settings": settings, "status": status}

    def set_settings(self, settings: dict) -> None:
        """A change answered the new /api/settings: show it at once."""
        if isinstance(settings, dict) and "processor" in settings:
            self.async_set_updated_data({**(self.data or {}), "settings": settings})

    # helpers over the data
    @property
    def settings(self) -> dict:
        return (self.data or {}).get("settings") or {}

    @property
    def status(self) -> dict:
        return (self.data or {}).get("status") or {}

    def active_profile(self) -> dict | None:
        s = self.settings
        for p in s.get("profiles") or []:
            if p.get("id") == s.get("active_profile"):
                return p
        return None

    def values(self) -> dict:
        """Every setting's current value: the processor's and the active profile's."""
        out = dict(self.settings.get("processor") or {})
        out.update(self.active_profile() or {})
        return out


def when_met(entry: dict, values: dict) -> bool:
    """The schema's `when`: the entry shows only while those settings have those values."""
    for key, want in (entry.get("when") or {}).items():
        cur = values.get(key)
        if isinstance(want, list):
            if cur not in want:
                return False
        elif cur != want:
            return False
    return True
