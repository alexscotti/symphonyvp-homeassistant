"""Config flow (host, zeroconf) and the options flow's menu pages."""

from __future__ import annotations

from ipaddress import ip_address

from homeassistant.config_entries import SOURCE_USER, SOURCE_ZEROCONF
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from custom_components.symphonyvp.const import DOMAIN

from .conftest import make_entry, setup_entry


def _zc(port: int, api: str = "1") -> ZeroconfServiceInfo:
    return ZeroconfServiceInfo(
        ip_address=ip_address("127.0.0.1"),
        ip_addresses=[ip_address("127.0.0.1")],
        hostname="symphony-vp-0.local.",
        name="SymphonyVP._symphonyvp._tcp.local.",
        port=port,
        type="_symphonyvp._tcp.local.",
        properties={"api": api, "model": "Fire TV Cube (3rd gen)"},
    )


async def test_user_flow(hass, box):
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert r["type"] is FlowResultType.FORM
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"host": "127.0.0.1", "port": box.port})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    assert r["data"] == {"host": "127.0.0.1", "port": box.port}
    assert r["result"].unique_id == "127.0.0.1"
    await hass.async_block_till_done()


async def test_user_flow_cannot_connect(hass, box):
    box.fail = True
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"host": "127.0.0.1", "port": box.port})
    assert r["type"] is FlowResultType.FORM
    assert r["errors"] == {"base": "cannot_connect"}


async def test_zeroconf_flow(hass, box):
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_ZEROCONF},
                                                  data=_zc(box.port))
    assert r["type"] is FlowResultType.FORM and r["step_id"] == "zeroconf_confirm"
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    assert r["result"].unique_id == "symphony-vp-0"
    assert r["data"] == {"host": "127.0.0.1", "port": box.port}
    await hass.async_block_till_done()


async def test_zeroconf_updates_host(hass, box):
    entry = make_entry(box)
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, unique_id="symphony-vp-0",
                                           data={"host": "10.0.0.9", "port": box.port})
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_ZEROCONF},
                                                  data=_zc(box.port))
    assert r["type"] is FlowResultType.ABORT and r["reason"] == "already_configured"
    assert entry.data["host"] == "127.0.0.1"


async def test_zeroconf_other_api(hass, box):
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_ZEROCONF},
                                                  data=_zc(box.port, api="2"))
    assert r["type"] is FlowResultType.ABORT and r["reason"] == "unsupported_api"


async def test_options_flow_pages(hass, box):
    hass.states.async_set("input_boolean.lamp", "off")
    hass.states.async_set("sensor.temp", "20")
    hass.states.async_set("script.dim", "off")
    entry = await setup_entry(hass, box)

    r = await hass.config_entries.options.async_init(entry.entry_id)
    assert r["type"] is FlowResultType.MENU
    assert r["menu_options"] == ["add_page", "save"]
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "add_page"})
    assert r["step_id"] == "add_page"
    r = await hass.config_entries.options.async_configure(
        r["flow_id"], {"title": "Room", "entities": ["sensor.temp", "input_boolean.lamp"]})
    assert r["type"] is FlowResultType.MENU
    assert r["menu_options"] == ["add_page", "edit_page_select", "remove_page", "save"]
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "add_page"})
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"title": "  ", "entities": []})
    assert r["errors"] == {"title": "title_required"}
    r = await hass.config_entries.options.async_configure(
        r["flow_id"], {"title": "Scenes", "entities": ["script.dim"]})
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "save"})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    pages = entry.options["pages"]
    assert [p["title"] for p in pages] == ["Room", "Scenes"]
    assert pages[0]["entities"] == ["sensor.temp", "input_boolean.lamp"]
    room_id = pages[0]["id"]
    await hass.async_block_till_done()

    # edit: reorder and rename; remove the other
    r = await hass.config_entries.options.async_init(entry.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "edit_page_select"})
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"page": room_id})
    assert r["step_id"] == "edit_page"
    r = await hass.config_entries.options.async_configure(
        r["flow_id"], {"title": "Living room", "entities": ["input_boolean.lamp", "sensor.temp"]})
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "remove_page"})
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"page": pages[1]["id"]})
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "save"})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["pages"] == [{"id": room_id, "title": "Living room",
                                       "entities": ["input_boolean.lamp", "sensor.temp"]}]
    await hass.async_block_till_done()
    # the reloaded entry publishes the page as saved
    from .conftest import wait_for
    await wait_for(lambda: (box.page("homeassistant", room_id) or {}).get("title") == "Living room")
    assert [r["id"] for r in box.page("homeassistant", room_id)["rows"]] == \
        ["input_boolean.lamp", "sensor.temp"]
    await hass.config_entries.async_unload(entry.entry_id)
