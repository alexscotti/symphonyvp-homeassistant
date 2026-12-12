"""Base entity for SymphonyVP."""

from __future__ import annotations

from collections.abc import Awaitable
from typing import Any

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import SymphonyVPError
from .const import DOMAIN
from .coordinator import SymphonyVPCoordinator, when_met


class SymphonyVPEntity(CoordinatorEntity[SymphonyVPCoordinator]):
    """An entity of one box."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: SymphonyVPCoordinator, unique_suffix: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_unique_id = f"{entry.unique_id or entry.entry_id}_{unique_suffix}"
        info = coordinator.info
        client = coordinator.client
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.unique_id or entry.entry_id)},
            manufacturer="SymphonyVP",
            name=entry.title,
            model=info.get("model"),
            sw_version=info.get("version"),
            configuration_url=client.url + "/",
        )

    async def _call(self, coro: Awaitable[Any]) -> Any:
        """Run a box call; a refused or failed one is an error the user sees."""
        try:
            return await coro
        except SymphonyVPError as err:
            raise HomeAssistantError(f"SymphonyVP: {err}") from err


class SettingEntity(SymphonyVPEntity):
    """A setting from /api/schema: `scope` is "processor" or "profile"."""

    def __init__(self, coordinator: SymphonyVPCoordinator, scope: str, schema_entry: dict) -> None:
        super().__init__(coordinator, f"{scope}_{schema_entry['key']}")
        self.scope = scope
        self.entry = schema_entry
        self.key = schema_entry["key"]
        self._attr_name = schema_entry.get("label") or self.key

    @property
    def available(self) -> bool:
        if not super().available:
            return False
        if self.scope == "profile" and self.coordinator.active_profile() is None:
            return False
        return when_met(self.entry, self.coordinator.values())

    @property
    def current(self) -> Any:
        if self.scope == "processor":
            return (self.coordinator.settings.get("processor") or {}).get(self.key)
        return (self.coordinator.active_profile() or {}).get(self.key)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attrs: dict[str, Any] = {"key": self.key, "scope": self.scope}
        if self.entry.get("group"):
            attrs["group"] = self.entry["group"]
        return attrs

    async def write(self, value: Any) -> None:
        """Write the setting through the documented endpoint for its scope."""
        if self.scope == "processor":
            settings = await self._call(self.coordinator.client.patch_processor({self.key: value}))
        else:
            profile = self.coordinator.active_profile()
            if profile is None:
                raise HomeAssistantError("SymphonyVP: no active profile")
            settings = await self._call(
                self.coordinator.client.patch_profile(profile["id"], {self.key: value})
            )
        self.coordinator.set_settings(settings)


def schema_entries(coordinator: SymphonyVPCoordinator, kind: str):
    """(scope, entry) for each schema entry of that type."""
    schema = coordinator.schema or {}
    for scope in ("processor", "profile"):
        for entry in schema.get(scope) or []:
            if isinstance(entry, dict) and entry.get("type") == kind and entry.get("key"):
                yield scope, entry
