"""Number entities: the box's number settings."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import SettingEntity, schema_entries


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data.coordinator
    async_add_entities(
        SettingNumber(coordinator, scope, e) for scope, e in schema_entries(coordinator, "number")
    )


class SettingNumber(SettingEntity, NumberEntity):
    """A number setting with the schema's range, step and unit."""

    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator, scope, schema_entry) -> None:
        super().__init__(coordinator, scope, schema_entry)
        if schema_entry.get("min") is not None:
            self._attr_native_min_value = float(schema_entry["min"])
        if schema_entry.get("max") is not None:
            self._attr_native_max_value = float(schema_entry["max"])
        if schema_entry.get("step"):
            self._attr_native_step = float(schema_entry["step"])
        self._attr_native_unit_of_measurement = schema_entry.get("unit")

    @property
    def native_value(self) -> float | None:
        cur = self.current
        return float(cur) if isinstance(cur, (int, float)) and not isinstance(cur, bool) else None

    async def async_set_native_value(self, value: float) -> None:
        step = self.entry.get("step")
        if isinstance(step, int) and float(value).is_integer():
            value = int(value)
        await self.write(value)
