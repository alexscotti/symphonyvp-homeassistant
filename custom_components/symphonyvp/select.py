"""Select entities: the box's choice settings, and the active profile."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import SettingEntity, SymphonyVPEntity, schema_entries


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data.coordinator
    entities: list[SelectEntity] = [ActiveProfileSelect(coordinator)]
    entities += [SettingSelect(coordinator, scope, e) for scope, e in schema_entries(coordinator, "choice")]
    async_add_entities(entities)


class SettingSelect(SettingEntity, SelectEntity):
    """A choice setting; the options are the schema's labels."""

    def __init__(self, coordinator, scope, schema_entry) -> None:
        super().__init__(coordinator, scope, schema_entry)
        self._choices: list[tuple[object, str]] = []
        for c in schema_entry.get("choices") or []:
            if isinstance(c, (list, tuple)) and len(c) == 2:
                self._choices.append((c[0], str(c[1])))
            else:
                self._choices.append((c, str(c)))
        self._attr_options = [label for _, label in self._choices]

    @property
    def current_option(self) -> str | None:
        cur = self.current
        for value, label in self._choices:
            if value == cur:
                return label
        return None

    async def async_select_option(self, option: str) -> None:
        for value, label in self._choices:
            if label == option:
                await self.write(value)
                return
        raise ServiceValidationError(f"{option!r} is not an option of {self.name}")


class ActiveProfileSelect(SymphonyVPEntity, SelectEntity):
    """The active profile, by name."""

    _attr_translation_key = "active_profile"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "active_profile")

    def _named(self) -> list[tuple[str, str]]:
        profiles = self.coordinator.settings.get("profiles") or []
        names = [p.get("name") or p.get("id") for p in profiles]
        out = []
        for p, name in zip(profiles, names):
            label = name if names.count(name) == 1 else f"{name} ({p.get('id')})"
            out.append((p.get("id"), label))
        return out

    @property
    def options(self) -> list[str]:
        return [label for _, label in self._named()]

    @property
    def current_option(self) -> str | None:
        active = self.coordinator.settings.get("active_profile")
        for pid, label in self._named():
            if pid == active:
                return label
        return None

    async def async_select_option(self, option: str) -> None:
        for pid, label in self._named():
            if label == option:
                self.coordinator.set_settings(await self._call(self.coordinator.client.set_active(pid)))
                return
        raise ServiceValidationError(f"{option!r} is not a profile")
