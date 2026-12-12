"""Services: show_message, open_menu, close_menu, send_key."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv

from .api import SymphonyVPError
from .const import DOMAIN, MENU_KEYS, MENU_OWNER, OSD_AREA

ATTR_ENTRY = "config_entry_id"

_BASE = {vol.Optional(ATTR_ENTRY): cv.string}

SHOW_MESSAGE_SCHEMA = vol.Schema({
    **_BASE,
    vol.Required("text"): cv.string,
    vol.Optional("area", default=OSD_AREA): cv.string,
    vol.Optional("seconds"): vol.All(vol.Coerce(float), vol.Range(min=0, max=3600)),
})
OPEN_MENU_SCHEMA = vol.Schema({**_BASE, vol.Optional("page"): cv.string})
CLOSE_MENU_SCHEMA = vol.Schema(_BASE)
SEND_KEY_SCHEMA = vol.Schema({**_BASE, vol.Required("key"): vol.In(MENU_KEYS)})


def _entry(hass: HomeAssistant, call: ServiceCall):
    entries = [e for e in hass.config_entries.async_entries(DOMAIN)
               if e.state is ConfigEntryState.LOADED]
    wanted = call.data.get(ATTR_ENTRY)
    if wanted:
        entries = [e for e in entries if e.entry_id == wanted]
        if not entries:
            raise ServiceValidationError(f"No loaded SymphonyVP entry {wanted}")
    if not entries:
        raise ServiceValidationError("No SymphonyVP is set up")
    if len(entries) > 1:
        raise ServiceValidationError("More than one SymphonyVP: give config_entry_id")
    return entries[0]


async def _box(coro):
    try:
        return await coro
    except SymphonyVPError as err:
        raise HomeAssistantError(f"SymphonyVP: {err}") from err


def async_setup_services(hass: HomeAssistant) -> None:
    async def show_message(call: ServiceCall) -> None:
        data = _entry(hass, call).runtime_data
        await _box(data.client.osd_show(call.data["area"], call.data["text"], call.data.get("seconds")))

    async def open_menu(call: ServiceCall) -> None:
        data = _entry(hass, call).runtime_data
        page = call.data.get("page")
        if page:
            page_id = data.bridge.page_id_for(page)
            if page_id is None:
                raise ServiceValidationError(f"No menu page {page!r}")
            await _box(data.client.menu_open(MENU_OWNER, page_id))
        else:
            await _box(data.client.menu_open())

    async def close_menu(call: ServiceCall) -> None:
        data = _entry(hass, call).runtime_data
        await _box(data.client.menu_close())

    async def send_key(call: ServiceCall) -> ServiceResponse:
        data = _entry(hass, call).runtime_data
        used: Any = await _box(data.client.menu_key(call.data["key"]))
        return {"used": bool(used)}

    hass.services.async_register(DOMAIN, "show_message", show_message, schema=SHOW_MESSAGE_SCHEMA)
    hass.services.async_register(DOMAIN, "open_menu", open_menu, schema=OPEN_MENU_SCHEMA)
    hass.services.async_register(DOMAIN, "close_menu", close_menu, schema=CLOSE_MENU_SCHEMA)
    hass.services.async_register(DOMAIN, "send_key", send_key, schema=SEND_KEY_SCHEMA,
                                 supports_response=SupportsResponse.OPTIONAL)
