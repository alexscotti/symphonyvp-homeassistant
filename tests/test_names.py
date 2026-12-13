"""Entity names for colliding setting labels, and menu row labels without the device name."""

from __future__ import annotations

from homeassistant.helpers import device_registry as dr, entity_registry as er

from custom_components.symphonyvp.entity import setting_names
from custom_components.symphonyvp.menu import row_label

from .conftest import setup_entry, wait_for


async def test_lookahead_settings_named_apart(hass, box):
    await setup_entry(hass, box)
    reg = er.async_get(hass)
    time_id = reg.async_get_entity_id("select", "symphonyvp", "symphony-vp-test_processor_lookahead_ms")
    frames_id = reg.async_get_entity_id("select", "symphonyvp", "symphony-vp-test_processor_lookahead")
    assert hass.states.get(time_id).name == "SymphonyVP (test) Look-ahead (time)"
    assert hass.states.get(frames_id).name == "SymphonyVP (test) Look-ahead (frames)"
    assert time_id.endswith("look_ahead_time") and frames_id.endswith("look_ahead_frames")
    assert hass.states.get(frames_id).state == "unavailable"   # Look-ahead In is Time
    # names that do not collide stay the box's labels
    assert hass.states.get(
        reg.async_get_entity_id("select", "symphonyvp", "symphony-vp-test_profile_curve")
    ).name == "SymphonyVP (test) Curve"


def test_setting_names_fallbacks():
    schema = {"processor": [
        {"key": "a", "label": "X", "unit": "ms"},
        {"key": "b", "label": "X", "unit": "frames"},
        {"key": "c", "label": "Y", "when": {"m": ["p", "q"]}},
        {"key": "d", "label": "Y", "when": {"m": "r"}},
        {"key": "e", "label": "Z"},
        {"key": "f", "label": "Z"},
    ], "profile": [{"key": "g", "label": "Solo"}]}
    assert setting_names(schema) == {
        ("processor", "a"): "X (ms)", ("processor", "b"): "X (frames)",
        ("processor", "c"): "Y (p/q)", ("processor", "d"): "Y (r)",
        ("processor", "e"): "Z (e)", ("processor", "f"): "Z (f)",
        ("profile", "g"): "Solo"}


async def test_menu_labels_without_device_name(hass, box):
    # another integration's device entity with a name of its own, one without
    # has_entity_name whose friendly name repeats the device's, and a plain entity
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    ce = MockConfigEntry(domain="demo")
    ce.add_to_hass(hass)
    dev = dr.async_get(hass).async_get_or_create(config_entry_id=ce.entry_id,
                                                 identifiers={("demo", "tv")}, name="Living TV")
    reg = er.async_get(hass)
    reg.async_get_or_create("switch", "demo", "power", device_id=dev.id, has_entity_name=True,
                            original_name="Power", suggested_object_id="living_tv_power")
    reg.async_get_or_create("sensor", "demo", "temp", device_id=dev.id,
                            suggested_object_id="living_tv_temp")
    hass.states.async_set("switch.living_tv_power", "on", {"friendly_name": "Living TV Power"})
    hass.states.async_set("sensor.living_tv_temp", "30", {"friendly_name": "Living TV Temperature"})
    hass.states.async_set("sensor.outside", "5", {"friendly_name": "Outside"})
    assert row_label(hass, "switch.living_tv_power", hass.states.get("switch.living_tv_power")) == "Power"
    assert row_label(hass, "sensor.living_tv_temp", hass.states.get("sensor.living_tv_temp")) == "Temperature"
    assert row_label(hass, "sensor.outside", hass.states.get("sensor.outside")) == "Outside"

    # the box's own entities on a page
    await setup_entry(hass, box)
    sym = lambda kind, uid: reg.async_get_entity_id(kind, "symphonyvp", f"symphony-vp-test_{uid}")  # noqa: E731
    ids = [sym("select", "active_profile"), sym("select", "profile_curve"),
           sym("sensor", "status_hdr"), sym("select", "processor_lookahead_ms"),
           "switch.living_tv_power", "sensor.outside"]
    entry = hass.config_entries.async_entries("symphonyvp")[0]
    hass.config_entries.async_update_entry(
        entry, options={"pages": [{"id": "p", "title": "P", "entities": ids}]})
    await hass.async_block_till_done()
    await wait_for(lambda: box.page("homeassistant", "p") is not None)
    labels = [r["label"] for r in box.page("homeassistant", "p")["rows"]]
    assert labels == ["Profile", "Curve", "HDR", "Look-ahead (time)", "Power", "Outside"]
    await hass.config_entries.async_unload(entry.entry_id)
