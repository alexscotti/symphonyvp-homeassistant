"""Services: show_message, open_menu, close_menu, send_key."""

from __future__ import annotations

import pytest

from homeassistant.exceptions import ServiceValidationError

from custom_components.symphonyvp.const import DOMAIN

from .conftest import setup_entry, wait_for
from .fakebox import FakeBox

PAGES = [{"id": "room", "title": "Room", "entities": ["sensor.temp"]}]


async def test_show_message(hass, box):
    await setup_entry(hass, box)
    await hass.services.async_call(DOMAIN, "show_message", {"text": "Dinner"}, blocking=True)
    assert box.osd_shown[-1] == {"area": "homeassistant", "text": "Dinner"}
    await hass.services.async_call(DOMAIN, "show_message",
                                   {"text": "Hi", "area": "homeassistant", "seconds": 0}, blocking=True)
    assert box.osd_shown[-1] == {"area": "homeassistant", "text": "Hi", "seconds": 0}


async def test_open_close_and_keys(hass, box):
    hass.states.async_set("sensor.temp", "20")
    entry = await setup_entry(hass, box, PAGES)
    await wait_for(lambda: box.page("homeassistant", "room") is not None)

    r = await hass.services.async_call(DOMAIN, "send_key", {"key": "down"}, blocking=True,
                                       return_response=True)
    assert r == {"used": False}                      # closed: the box's 409

    await hass.services.async_call(DOMAIN, "open_menu", {"page": "room"}, blocking=True)
    assert box.open == ("homeassistant", "room")
    await hass.services.async_call(DOMAIN, "close_menu", {}, blocking=True)
    assert not box.menu_is_open
    await hass.services.async_call(DOMAIN, "open_menu", {"page": "ROOM"}, blocking=True)
    assert box.open == ("homeassistant", "room")     # by title too
    await hass.services.async_call(DOMAIN, "open_menu", {}, blocking=True)
    assert box.menu_is_open and box.open is None
    assert ("POST", "/api/menu/open", {}) in box.requests

    r = await hass.services.async_call(DOMAIN, "send_key", {"key": "ok"}, blocking=True,
                                       return_response=True)
    assert r == {"used": True}
    assert box.keys == ["down", "ok"]
    await wait_for(lambda: entry.runtime_data.bridge.menu_open)

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "open_menu", {"page": "nope"}, blocking=True)
    with pytest.raises(Exception):
        await hass.services.async_call(DOMAIN, "send_key", {"key": "play"}, blocking=True)
    await hass.config_entries.async_unload(entry.entry_id)


async def test_two_boxes_need_an_entry(hass, box, socket_enabled):
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    first = await setup_entry(hass, box)
    other = FakeBox()
    await other.start()
    try:
        second = MockConfigEntry(domain=DOMAIN, title="Other", unique_id="other",
                                 data={"host": "127.0.0.1", "port": other.port})
        second.add_to_hass(hass)
        assert await hass.config_entries.async_setup(second.entry_id)
        await hass.async_block_till_done()
        with pytest.raises(ServiceValidationError):
            await hass.services.async_call(DOMAIN, "show_message", {"text": "x"}, blocking=True)
        await hass.services.async_call(DOMAIN, "show_message",
                                       {"text": "x", "config_entry_id": second.entry_id}, blocking=True)
        assert other.osd_shown and not box.osd_shown
        await hass.config_entries.async_unload(second.entry_id)
        await hass.config_entries.async_unload(first.entry_id)
    finally:
        await other.stop()
