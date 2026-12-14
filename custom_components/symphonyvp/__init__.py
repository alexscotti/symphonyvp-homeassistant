"""SymphonyVP: the video processor's settings, readings and on-screen menu in Home Assistant."""

from __future__ import annotations

from dataclasses import dataclass
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_create_clientsession, async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .api import SymphonyVPClient, SymphonyVPError
from .const import CONF_PAGES, DEFAULT_PORT, DOMAIN, OSD_AREA, OSD_AREA_DEFAULTS
from .coordinator import SymphonyVPCoordinator
from .menu import MenuBridge
from .services import async_setup_services

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.BUTTON, Platform.NUMBER, Platform.SELECT, Platform.SENSOR]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


@dataclass
class SymphonyVPData:
    client: SymphonyVPClient
    coordinator: SymphonyVPCoordinator
    bridge: MenuBridge


type SymphonyVPConfigEntry = ConfigEntry[SymphonyVPData]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: SymphonyVPConfigEntry) -> bool:
    host = entry.data[CONF_HOST]
    port = entry.data.get(CONF_PORT, DEFAULT_PORT)
    client = SymphonyVPClient(async_get_clientsession(hass), host, port)
    try:
        info = await client.info()
        schema = await client.schema()
    except SymphonyVPError as err:
        raise ConfigEntryNotReady(f"SymphonyVP at {host}: {err}") from err

    coordinator = SymphonyVPCoordinator(hass, entry, client, info, schema)
    await coordinator.async_config_entry_first_refresh()

    # The long poll gets its own session, so it never waits behind other calls.
    events_client = SymphonyVPClient(async_create_clientsession(hass), host, port)

    def on_boot_change() -> None:
        hass.async_create_task(_check_schema(hass, entry))

    def refresh_now(_data: dict) -> None:
        # the delay, output and aspect sensors follow at once, not at the next poll
        # (not the debounced request: a new film sends several events together)
        hass.async_create_task(coordinator.async_refresh())

    bridge = MenuBridge(hass, entry, client, events_client,
                        list(entry.options.get(CONF_PAGES) or []), on_boot_change,
                        refresh_now, on_output=refresh_now, on_aspect=refresh_now)
    entry.runtime_data = SymphonyVPData(client, coordinator, bridge)

    await _ensure_osd_area(client)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await bridge.async_start()
    entry.async_on_unload(entry.add_update_listener(_options_updated))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SymphonyVPConfigEntry) -> bool:
    await entry.runtime_data.bridge.async_stop()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _options_updated(hass: HomeAssistant, entry: SymphonyVPConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def _check_schema(hass: HomeAssistant, entry: SymphonyVPConfigEntry) -> None:
    """After the box restarted (maybe into an update): a new schema rebuilds the entities."""
    data = entry.runtime_data
    try:
        schema = await data.client.schema()
        info = await data.client.info()
    except SymphonyVPError:
        return
    if schema != data.coordinator.schema or info.get("version") != data.coordinator.info.get("version"):
        _LOGGER.info("SymphonyVP %s: new software or settings; reloading", data.client.host)
        hass.config_entries.async_schedule_reload(entry.entry_id)


async def _ensure_osd_area(client: SymphonyVPClient) -> None:
    """Define the show_message area once; a user's later edits on the box are kept."""
    try:
        osd = await client.osd()
        if not any(a.get("name") == OSD_AREA for a in osd.get("areas") or []):
            await client.put_osd_area(OSD_AREA, OSD_AREA_DEFAULTS)
    except SymphonyVPError as err:
        _LOGGER.debug("SymphonyVP: could not define the %s area: %s", OSD_AREA, err)
