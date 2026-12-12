"""Rows the box would refuse: the bridge never sends them, and a refused page is not fatal."""

from __future__ import annotations

from pytest_homeassistant_custom_component.common import async_capture_events

from custom_components.symphonyvp.menu import entity_row

from .boxrules import menu_page, menu_row
from .conftest import setup_entry, wait_for

OWNER = "homeassistant"
LONG = "x" * 300


def _state(hass, entity_id, state, **attrs):
    hass.states.async_set(entity_id, state, attrs)
    return hass.states.get(entity_id)


async def test_unknown_and_unavailable_become_info(hass):
    for eid, st in (("input_number.a", "unknown"), ("number.b", "unavailable"),
                    ("select.c", "unknown"), ("switch.d", "unavailable"), ("sensor.e", "unknown")):
        row = entity_row(eid, _state(hass, eid, st, min=0, max=10, step=1, options=["a"]))
        assert row["type"] == "info" and row["value_label"] == "Unavailable"
        assert row["enabled"] is False
        menu_row(row)
    # a button or scene is "unknown" until first used: still an action
    assert entity_row("button.f", _state(hass, "button.f", "unknown"))["type"] == "action"
    assert entity_row("scene.g", _state(hass, "scene.g", "unknown"))["type"] == "action"


async def test_rows_within_the_box_limits(hass):
    rows = [
        entity_row("select.none", _state(hass, "select.none", "a", options=[])),
        entity_row("select.long", _state(hass, "select.long", LONG[:255], friendly_name=LONG,
                                          options=[LONG, "", *[str(i) for i in range(1500)]])),
        entity_row("number.nomax", _state(hass, "number.nomax", "5", min=0)),
        entity_row("number.bad", _state(hass, "number.bad", "abc", min=0, max=10, step=1)),
        entity_row("number.ok", _state(hass, "number.ok", "5", min=0, max=10, step=0.5,
                                       unit_of_measurement=LONG)),
        entity_row("sensor.long", _state(hass, "sensor.long", LONG[:255], unit_of_measurement="W")),
    ]
    for r in rows:
        menu_row(r)                     # the box takes each
    assert rows[0]["type"] == "info"
    long = rows[1]
    assert long["type"] == "choice" and len(long["options"]) == 1000
    assert len(long["label"]) == 120 and long["label"].endswith("...")
    assert long["options"][0]["label"].endswith("...") and long["options"][0]["value"] == LONG
    assert long["options"][1]["label"] == "-"
    assert rows[2]["type"] == "info" and rows[3]["type"] == "info"
    assert rows[4]["type"] == "number" and len(rows[4]["unit"]) == 120


async def test_page_with_bad_entities_is_taken_and_events_flow(hass, box):
    hass.states.async_set("input_number.vol", "unknown", {"min": 0, "max": 10, "step": 1})
    ids = ["input_number.vol"] + [f"sensor.s{i}" for i in range(150)]
    for eid in ids[1:]:
        hass.states.async_set(eid, "1", {"friendly_name": LONG})
    entry = await setup_entry(hass, box, [{"id": "big", "title": LONG, "entities": ids}])
    bridge = entry.runtime_data.bridge
    await wait_for(lambda: box.page(OWNER, "big") is not None)
    assert box.refused == []
    page = box.page(OWNER, "big")
    assert len(page["rows"]) == 100 and len(page["title"]) == 120
    menu_page("big", page)
    # a long error message is cut to the box's 200
    bridge._message["big"] = "bad " * 100
    await bridge.put_page("big")
    assert len(box.page(OWNER, "big")["message"]) == 200 and box.refused == []

    events = async_capture_events(hass, "symphonyvp_key")
    await box.emit(type="key", key="up", source="ir")
    await wait_for(lambda: events)
    await hass.config_entries.async_unload(entry.entry_id)


async def test_refused_page_is_skipped(hass, box):
    hass.states.async_set("sensor.t", "1")
    box.refuse_pages.add("bad")
    entry = await setup_entry(hass, box, [
        {"id": "bad", "title": "Bad", "entities": ["sensor.t"]},
        {"id": "good", "title": "Good", "entities": ["sensor.t"]}])
    bridge = entry.runtime_data.bridge
    await wait_for(lambda: box.page(OWNER, "good") is not None)
    assert box.page(OWNER, "bad") is None and box.refused
    events = async_capture_events(hass, "symphonyvp_key")
    await box.emit(type="key", key="down", source="bluetooth")
    await wait_for(lambda: events)
    assert bridge.boot_id == box.boot_id          # never dropped into reconnecting
    await hass.config_entries.async_unload(entry.entry_id)


async def test_slow_menu_calls(hass, box):
    hass.states.async_set("sensor.t", "1")
    entry = await setup_entry(hass, box, [{"id": "p", "title": "P", "entities": ["sensor.t"]}])
    await wait_for(lambda: box.page(OWNER, "p") is not None)
    box.menu_delay = 2.5
    await hass.services.async_call("symphonyvp", "open_menu", {"page": "P"}, blocking=True)
    r = await hass.services.async_call("symphonyvp", "send_key", {"key": "ok"}, blocking=True,
                                       return_response=True)
    assert r == {"used": True}
    await hass.services.async_call("symphonyvp", "close_menu", {}, blocking=True)
    assert not box.menu_is_open
    await hass.config_entries.async_unload(entry.entry_id)
