"""The menu bridge against the fake box."""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
from pytest_homeassistant_custom_component.common import async_capture_events, async_fire_time_changed

from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from custom_components.symphonyvp.menu import MenuBridge, box_lang

from .conftest import setup_entry, wait_for

OWNER = "homeassistant"


async def _helpers(hass) -> None:
    assert await async_setup_component(hass, "input_select", {"input_select": {
        "mode": {"name": "Mode", "options": ["Film", "Game", "Sport"], "initial": "Film"}}})
    assert await async_setup_component(hass, "input_boolean", {"input_boolean": {
        "lamp": {"name": "Lamp", "initial": False}}})
    assert await async_setup_component(hass, "input_number", {"input_number": {
        "volume": {"name": "Volume", "min": -80, "max": 0, "step": 0.5, "initial": -30,
                   "unit_of_measurement": "dB"}}})
    assert await async_setup_component(hass, "input_button", {"input_button": {
        "ring": {"name": "Ring"}}})
    assert await async_setup_component(hass, "script", {"script": {
        "dim": {"alias": "Dim the room", "sequence": [
            {"action": "input_boolean.turn_on", "target": {"entity_id": "input_boolean.lamp"}}]}}})
    hass.states.async_set("sensor.room_temp", "21.5",
                          {"unit_of_measurement": "°C", "friendly_name": "Room"})
    await hass.async_block_till_done()


PAGES = [
    {"id": "room", "title": "Room", "entities": [
        "input_select.mode", "input_boolean.lamp", "input_number.volume",
        "input_button.ring", "script.dim", "sensor.room_temp", "sensor.missing"]},
    {"id": "second", "title": "Second", "entities": ["input_boolean.lamp"]},
]


@pytest.fixture
async def menu(hass, box):
    await _helpers(hass)
    entry = await setup_entry(hass, box, PAGES)
    bridge: MenuBridge = entry.runtime_data.bridge
    await wait_for(lambda: bridge.boot_id == box.boot_id and box.page(OWNER, "second"))
    yield entry, bridge
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_pages_published(hass, box, menu):
    room = box.page(OWNER, "room")
    assert room["title"] == "Room" and room["root"] is True and room["lang"] == "en"
    assert "ack" not in room
    rows = {r["id"]: r for r in room["rows"]}
    assert [r["id"] for r in room["rows"]] == PAGES[0]["entities"]
    assert rows["input_select.mode"] == {
        "id": "input_select.mode", "label": "Mode", "type": "choice", "value": "Film",
        "value_label": "Film", "options": [{"value": o, "label": o} for o in ("Film", "Game", "Sport")]}
    assert rows["input_boolean.lamp"]["type"] == "choice"
    assert rows["input_boolean.lamp"]["value"] == "off"
    assert rows["input_boolean.lamp"]["options"] == [{"value": "on", "label": "On"},
                                                     {"value": "off", "label": "Off"}]
    vol = rows["input_number.volume"]
    assert vol["type"] == "number" and vol["value"] == -30.0
    assert (vol["min"], vol["max"], vol["step"], vol["unit"]) == (-80.0, 0.0, 0.5, "dB")
    assert rows["input_button.ring"]["type"] == "action"
    assert rows["script.dim"] == {"id": "script.dim", "label": "Dim the room", "type": "action"}
    assert rows["sensor.room_temp"]["type"] == "info"
    assert rows["sensor.room_temp"]["value_label"] == "21.5 °C"
    assert rows["sensor.missing"]["enabled"] is False
    assert rows["sensor.missing"]["value_label"] == "Unavailable"


async def test_change_select_acked(hass, box, menu):
    ev = await box.user_change(OWNER, "room", "input_select.mode", "Game")
    await wait_for(lambda: not box.is_pending(OWNER, "room", "input_select.mode"))
    assert hass.states.get("input_select.mode").state == "Game"
    assert box.page(OWNER, "room")["ack"] == ev["seq"]
    assert box.row(OWNER, "room", "input_select.mode")["value"] == "Game"
    assert "message" not in box.page(OWNER, "room")


async def test_change_switch_and_number(hass, box, menu):
    await box.user_change(OWNER, "room", "input_boolean.lamp", "on")
    await wait_for(lambda: hass.states.get("input_boolean.lamp").state == "on")
    await box.user_change(OWNER, "room", "input_number.volume", -20.5)
    await wait_for(lambda: hass.states.get("input_number.volume").state == "-20.5")
    await wait_for(lambda: not box.is_pending(OWNER, "room", "input_number.volume"))
    assert box.row(OWNER, "room", "input_number.volume")["value"] == -20.5
    # the lamp is also on the second page: that page follows too
    await wait_for(lambda: box.row(OWNER, "second", "input_boolean.lamp")["value"] == "on")


async def test_change_refused_sets_message(hass, box, menu):
    ev = await box.user_change(OWNER, "room", "input_select.mode", "Opera")
    await wait_for(lambda: not box.is_pending(OWNER, "room", "input_select.mode"))
    page = box.page(OWNER, "room")
    assert page["ack"] == ev["seq"]
    assert page["message"].startswith("Mode:")
    assert box.row(OWNER, "room", "input_select.mode")["value"] == "Film"
    # the next good change clears the message
    await box.user_change(OWNER, "room", "input_select.mode", "Sport")
    await wait_for(lambda: hass.states.get("input_select.mode").state == "Sport")
    await wait_for(lambda: "message" not in box.page(OWNER, "room"))


async def test_state_change_elsewhere_republishes(hass, box, menu):
    n = len(box.puts)
    await hass.services.async_call("input_select", "select_option",
                                   {"entity_id": "input_select.mode", "option": "Sport"}, blocking=True)
    await wait_for(lambda: box.row(OWNER, "room", "input_select.mode")["value"] == "Sport")
    hass.states.async_set("sensor.room_temp", "22.0",
                          {"unit_of_measurement": "°C", "friendly_name": "Room"})
    await wait_for(lambda: box.row(OWNER, "room", "sensor.room_temp")["value"] == "22.0")
    assert len(box.puts) > n


async def test_held_steps_collapse_to_newest(hass, box, menu):
    _, bridge = menu
    calls = []
    gate = asyncio.Event()
    real = bridge._service

    async def slow(domain, service, data):
        calls.append(data.get("value"))
        if len(calls) == 1:
            await gate.wait()
        await real(domain, service, data)

    bridge._service = slow
    await box.user_change(OWNER, "room", "input_number.volume", -29.5)
    await wait_for(lambda: len(calls) == 1)
    await box.user_change(OWNER, "room", "input_number.volume", -29.0)
    await box.user_change(OWNER, "room", "input_number.volume", -28.5)
    last = await box.user_change(OWNER, "room", "input_number.volume", -28.0)
    await asyncio.sleep(0.2)
    puts_before = len(box.puts)
    gate.set()
    await wait_for(lambda: not box.is_pending(OWNER, "room", "input_number.volume"))
    assert calls == [-29.5, -28.0]
    assert hass.states.get("input_number.volume").state == "-28.0"
    assert box.page(OWNER, "room")["ack"] == last["seq"]
    # one PUT answers the newest step (none for the skipped one)
    acks = [b.get("ack") for o, p, b in box.puts[puts_before:] if p == "room"]
    assert acks[-1] == last["seq"]


async def test_ack_never_passes_a_change_in_flight(hass, box, menu):
    """Row A slow, row B quick: B's PUT must not ack A's change (A would lose its pending mark)."""
    _, bridge = menu
    gate = asyncio.Event()
    real = bridge._service

    async def slow_select(domain, service, data):
        if domain == "input_select":
            await gate.wait()
        await real(domain, service, data)

    bridge._service = slow_select
    a = await box.user_change(OWNER, "room", "input_select.mode", "Game")
    b = await box.user_change(OWNER, "room", "input_boolean.lamp", "on")
    await wait_for(lambda: hass.states.get("input_boolean.lamp").state == "on")
    await asyncio.sleep(0.2)
    assert box.page(OWNER, "room").get("ack", 0) < a["seq"]
    assert box.is_pending(OWNER, "room", "input_select.mode")
    gate.set()
    await wait_for(lambda: box.page(OWNER, "room").get("ack") == b["seq"])
    assert not box.is_pending(OWNER, "room", "input_select.mode")
    assert not box.is_pending(OWNER, "room", "input_boolean.lamp")


async def test_actions(hass, box, menu):
    events = async_capture_events(hass, "symphonyvp_menu_action")
    presses = []
    hass.bus.async_listen("state_changed", lambda e: presses.append(e.data["entity_id"])
                          if e.data["entity_id"] == "input_button.ring" else None)
    await box.emit(type="action", owner=OWNER, page="room", row="script.dim")
    await wait_for(lambda: hass.states.get("input_boolean.lamp").state == "on")
    await box.emit(type="action", owner=OWNER, page="room", row="input_button.ring")
    await wait_for(lambda: presses)
    await wait_for(lambda: len(events) == 2)
    assert events[0].data["entity_id"] == "script.dim"
    assert events[0].data["page"] == "room" and events[0].data["page_title"] == "Room"
    # another owner's action is not ours
    await box.emit(type="action", owner="symphony", page="room", row="script.dim")
    await asyncio.sleep(0.2)
    assert len(events) == 2


async def test_key_event(hass, box, menu):
    events = async_capture_events(hass, "symphonyvp_key")
    await box.emit(type="key", key="play_pause", source="bluetooth")
    await wait_for(lambda: events)
    assert events[0].data["key"] == "play_pause"
    assert events[0].data["source"] == "bluetooth"


async def test_delay_event(hass, box, menu):
    """A `delay` event: a bus event for automations, and the Picture delay sensor
    follows at once (not at the next 10 s poll)."""
    events = async_capture_events(hass, "symphonyvp_delay")
    box.status["audio"]["picture_ms"] = 1126
    await box.emit(type="delay", picture_ms=1126, lookahead_ms=1001, lookahead_frames=24, rate=23.976)
    await wait_for(lambda: events)
    assert events[0].data["picture_ms"] == 1126 and events[0].data["lookahead_frames"] == 24
    assert events[0].data["rate"] == 23.976 and events[0].data["host"]
    sensor = next(s for s in hass.states.async_all("sensor") if s.entity_id.endswith("picture_delay"))
    await wait_for(lambda: hass.states.get(sensor.entity_id).state == "1126")


async def test_delay_event_audio(hass, box, menu):
    """SymphonyVP 0.8.2 sends the Audio setting and Audio Offset with `delay`;
    AVR lip sync is 0 while the box carries the sound, else its delay_ms."""
    events = async_capture_events(hass, "symphonyvp_delay")
    sensor = next(s for s in hass.states.async_all("sensor") if s.entity_id.endswith("avr_lip_sync"))
    box.status["audio"].update(setting="off", picture_ms=1126, delay_ms=1146)
    await box.emit(type="delay", picture_ms=1126, lookahead_ms=1001, lookahead_frames=24, rate=23.976,
                   audio="off", audio_offset=20)
    await wait_for(lambda: events)
    assert events[0].data["audio"] == "off" and events[0].data["audio_offset"] == 20
    await wait_for(lambda: hass.states.get(sensor.entity_id).state == "1146")
    box.status["audio"]["setting"] = "on"
    await box.emit(type="delay", picture_ms=1126, lookahead_ms=1001, lookahead_frames=24, rate=23.976,
                   audio="on", audio_offset=20)
    await wait_for(lambda: len(events) == 2)
    await wait_for(lambda: hass.states.get(sensor.entity_id).state == "0")


async def test_output_event(hass, box, menu):
    """An `output` event: a bus event with the output and the input it is made
    from, and the Output signal sensor follows at once."""
    events = async_capture_events(hass, "symphonyvp_output")
    inp = {"present": True, "eotf": "PQ", "dolby_vision": False, "lldv": False, "max_cll": 1000,
           "max_fall": 400, "mastering_peak": 4000, "mastering_black": 0.005}
    box.status["output"].update(signal="HDR10", colorimetry="BT2020")
    await box.emit(type="output", mode="2160p23hz", colour_format="YUV422", depth=12, signal="HDR10",
                   colorimetry="BT2020", frame_packing=False, output_mode="hdr10", input=inp)
    await wait_for(lambda: events)
    d = events[0].data
    assert d["signal"] == "HDR10" and d["mode"] == "2160p23hz" and d["output_mode"] == "hdr10"
    assert d["input"]["mastering_peak"] == 4000 and d["frame_packing"] is False and d["host"]
    sensor = next(s for s in hass.states.async_all("sensor") if s.entity_id.endswith("output_signal"))
    await wait_for(lambda: hass.states.get(sensor.entity_id).state == "HDR10")


async def test_aspect_event(hass, box, menu):
    """An `aspect` event: a bus event, and the Aspect ratio sensor follows at
    once; unknown while the box searches."""
    events = async_capture_events(hass, "symphonyvp_aspect")
    sensor = next(s for s in hass.states.async_all("sensor") if s.entity_id.endswith("aspect_ratio"))
    box.status["aspect"].update(state="detected", ratio=1.85)
    await box.emit(type="aspect", state="detected", ratio=1.85)
    await wait_for(lambda: events)
    assert events[0].data["state"] == "detected" and events[0].data["ratio"] == 1.85 and events[0].data["host"]
    await wait_for(lambda: hass.states.get(sensor.entity_id).state == "1.85")
    box.status["aspect"].update(state="searching", ratio=None)
    await box.emit(type="aspect", state="searching", ratio=None)
    await wait_for(lambda: len(events) == 2)
    await wait_for(lambda: hass.states.get(sensor.entity_id).state == "unknown")
    assert hass.states.get(sensor.entity_id).attributes["detection"] == "searching"


async def test_lease_renewed(hass, box, menu):
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=21))
    await wait_for(lambda: (OWNER, 60) in box.lease_calls)


async def test_box_restart_republishes(hass, box, menu):
    _, bridge = menu
    await box.user_change(OWNER, "room", "input_select.mode", "Game")
    await wait_for(lambda: box.page(OWNER, "room").get("ack"))
    await box.restart()
    assert box.page(OWNER, "room") is None
    await wait_for(lambda: box.page(OWNER, "room") is not None and box.page(OWNER, "second") is not None)
    assert bridge.boot_id == box.boot_id
    assert "ack" not in box.page(OWNER, "room")   # the old box's seqs mean nothing now
    ev = await box.user_change(OWNER, "room", "input_select.mode", "Sport")
    await wait_for(lambda: box.page(OWNER, "room").get("ack") == ev["seq"])


async def test_connection_lost_republishes(hass, box, menu):
    _, bridge = menu
    box.fail = True
    async with box.cond:
        box.cond.notify_all()
    # the long poll fails at its next call; then the lease runs out on the box
    await box.emit(type="menu_closed", reason="timeout")
    await wait_for(lambda: bridge.boot_id is None)
    box.pages.clear()
    box.fail = False
    await wait_for(lambda: box.page(OWNER, "room") is not None, timeout=10)


async def test_door_republishes(hass, box, menu):
    box.pages[OWNER].pop("second")
    await box.emit(type="door", owner=OWNER, page="room", row="x", target="second")
    await wait_for(lambda: box.page(OWNER, "second") is not None)


async def test_unload_deletes_pages(hass, box, menu):
    entry, _ = menu
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert not box.pages.get(OWNER)


async def test_stale_pages_removed(hass, box):
    await _helpers(hass)
    box.pages[OWNER] = {"old": {"rows": []}}
    entry = await setup_entry(hass, box, PAGES[:1])
    await wait_for(lambda: box.page(OWNER, "room") is not None)
    assert box.page(OWNER, "old") is None
    await hass.config_entries.async_unload(entry.entry_id)


async def test_older_box_without_menu_api(hass, box):
    box.has_menu_api = False
    entry = await setup_entry(hass, box, PAGES[:1])
    await asyncio.sleep(0.2)
    assert entry.runtime_data.bridge.boot_id is None
    assert hass.states.get("sensor.symphonyvp_test_hdr").state == "PQ"
    await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize(("ha", "langs", "want"), [
    ("en", ["en", "zh"], "en"),
    ("zh-Hans", ["en", "zh", "ja"], "zh"),
    ("zh-Hant", ["en", "zh", "ja"], "zh"),
    ("ja", ["en", "zh", "ja"], "ja"),
    ("pt-BR", ["en", "zh", "ja"], "en"),
    ("ru", None, "en"),
])
def test_box_lang(ha, langs, want):
    assert box_lang(ha, langs) == want


async def test_page_lang_from_ha(hass, box):
    hass.config.language = "ja"
    await _helpers(hass)
    entry = await setup_entry(hass, box, PAGES[:1])
    await wait_for(lambda: box.page(OWNER, "room") is not None)
    assert box.page(OWNER, "room")["lang"] == "ja"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_page_lang_older_box(hass, box):
    hass.config.language = "ja"
    box.langs = []
    await _helpers(hass)
    entry = await setup_entry(hass, box, PAGES[:1])
    await wait_for(lambda: box.page(OWNER, "room") is not None)
    assert box.page(OWNER, "room")["lang"] == "en"
    await hass.config_entries.async_unload(entry.entry_id)
