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
        self._attr_name = setting_names(coordinator.schema).get((scope, self.key)) or self.key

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


def _when_text(entry: dict) -> str | None:
    """The `when` condition's value(s) as words: {"lookahead_unit": "time"} -> "time"."""
    when = entry.get("when") or {}
    if not when:
        return None
    parts = []
    for v in when.values():
        parts.append("/".join(str(x) for x in v) if isinstance(v, list) else str(v))
    return ", ".join(parts).lower()


def setting_names(schema: dict | None) -> dict[tuple[str, str], str]:
    """Each setting's entity name: its label, made distinct where labels collide.

    Settings sharing a label (the box's Look-ahead in time and in frames) get what
    tells them apart in the schema: the `when` condition's value, else the unit,
    else the key. The unique_id stays the key's, so this only renames.
    """
    entries = [(scope, e) for scope in ("processor", "profile")
               for e in (schema or {}).get(scope) or []
               if isinstance(e, dict) and e.get("key")]
    by_label: dict[str, list[tuple[str, dict]]] = {}
    for scope, e in entries:
        by_label.setdefault(e.get("label") or e["key"], []).append((scope, e))
    names: dict[tuple[str, str], str] = {}
    for label, group in by_label.items():
        if len(group) == 1:
            scope, e = group[0]
            names[(scope, e["key"])] = label
            continue
        for how in (_when_text, lambda e: str(e["unit"]) if e.get("unit") else None,
                    lambda e: e["key"]):
            tags = [how(e) for _, e in group]
            if all(tags) and len(set(tags)) == len(tags):
                break
        for (scope, e), tag in zip(group, tags):
            names[(scope, e["key"])] = f"{label} ({tag})"
    return names
