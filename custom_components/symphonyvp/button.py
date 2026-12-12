"""Buttons: the box's actions."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.button import ButtonDeviceClass, ButtonEntity, ButtonEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import SymphonyVPCoordinator
from .entity import SymphonyVPEntity


async def _restart(c: SymphonyVPCoordinator) -> None:
    await c.client.reboot()


async def _compare(c: SymphonyVPCoordinator) -> None:
    await c.client.compare(30)
    await c.async_request_refresh()


async def _bypass(c: SymphonyVPCoordinator) -> None:
    """Toggle the Processing setting between on and bypass."""
    cur = (c.settings.get("processor") or {}).get("processing")
    c.set_settings(await c.client.patch_processor({"processing": "on" if cur == "bypass" else "bypass"}))


async def _undo(c: SymphonyVPCoordinator) -> None:
    c.set_settings(await c.client.undo())


@dataclass(frozen=True, kw_only=True)
class ActionDescription(ButtonEntityDescription):
    press_fn: Callable[[SymphonyVPCoordinator], Awaitable[Any]]


BUTTONS: tuple[ActionDescription, ...] = (
    ActionDescription(key="restart", device_class=ButtonDeviceClass.RESTART,
                      entity_category=EntityCategory.CONFIG, press_fn=_restart),
    ActionDescription(key="compare", translation_key="compare", press_fn=_compare),
    ActionDescription(key="bypass", translation_key="bypass", press_fn=_bypass),
    ActionDescription(key="undo", translation_key="undo", press_fn=_undo),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data.coordinator
    async_add_entities(ActionButton(coordinator, d) for d in BUTTONS)


class ActionButton(SymphonyVPEntity, ButtonEntity):
    entity_description: ActionDescription

    def __init__(self, coordinator, description: ActionDescription) -> None:
        super().__init__(coordinator, f"button_{description.key}")
        self.entity_description = description

    async def async_press(self) -> None:
        await self._call(self.entity_description.press_fn(self.coordinator))
