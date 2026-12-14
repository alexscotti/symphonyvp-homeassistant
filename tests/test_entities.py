"""Entities built from /api/schema, /api/settings and /api/status."""

from __future__ import annotations

import pytest

from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from .conftest import setup_entry, wait_for


def _eid(hass, platform: str, suffix: str) -> str:
    reg = er.async_get(hass)
    eid = reg.async_get_entity_id(platform, "symphonyvp", f"symphony-vp-test_{suffix}")
    assert eid, suffix
    return eid


async def test_settings_entities(hass, box):
    await setup_entry(hass, box)
    # choice -> select, labels as options
    curve = hass.states.get(_eid(hass, "select", "profile_curve"))
    assert curve.state == "Spline"
    assert curve.attributes["options"] == ["Spline", "BT.2390"]
    black = hass.states.get(_eid(hass, "select", "profile_display_black"))
    assert black.state == "0.005"
    la = hass.states.get(_eid(hass, "select", "processor_lookahead_ms"))
    assert la.state == "Off"
    # number -> number with range, step, unit
    peak = hass.states.get(_eid(hass, "number", "profile_display_peak"))
    assert float(peak.state) == 200
    assert peak.attributes["min"] == 20 and peak.attributes["max"] == 4000
    assert peak.attributes["unit_of_measurement"] == "nits"
    off = hass.states.get(_eid(hass, "number", "processor_audio_offset"))
    assert off.attributes["step"] == 5
    # active profile
    prof = hass.states.get(_eid(hass, "select", "active_profile"))
    assert prof.state == "Projector"
    assert prof.attributes["options"] == ["Projector", "TV"]


async def test_write_settings(hass, box):
    await setup_entry(hass, box)
    curve = _eid(hass, "select", "profile_curve")
    await hass.services.async_call("select", "select_option",
                                   {"entity_id": curve, "option": "BT.2390"}, blocking=True)
    assert ("PATCH", "/api/profiles/p1", {"curve": "bt2390"}) in box.requests
    assert hass.states.get(curve).state == "BT.2390"

    peak = _eid(hass, "number", "profile_display_peak")
    await hass.services.async_call("number", "set_value", {"entity_id": peak, "value": 120},
                                   blocking=True)
    assert ("PATCH", "/api/profiles/p1", {"display_peak": 120}) in box.requests
    assert box.settings["profiles"][0]["display_peak"] == 120

    la = _eid(hass, "select", "processor_lookahead_ms")
    await hass.services.async_call("select", "select_option",
                                   {"entity_id": la, "option": "100 ms"}, blocking=True)
    assert ("PATCH", "/api/processor", {"lookahead_ms": 100}) in box.requests

    prof = _eid(hass, "select", "active_profile")
    await hass.services.async_call("select", "select_option", {"entity_id": prof, "option": "TV"},
                                   blocking=True)
    assert box.settings["active_profile"] == "p2"
    assert hass.states.get(prof).state == "TV"


async def test_write_refused(hass, box):
    await setup_entry(hass, box)
    peak = _eid(hass, "number", "processor_audio_offset")
    next(e for e in box.schema["processor"] if e["key"] == "audio_offset")["max"] = 10   # the box now refuses 400
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call("number", "set_value", {"entity_id": peak, "value": 100},
                                       blocking=True)


async def test_when_makes_unavailable(hass, box):
    await setup_entry(hass, box)
    contrast = _eid(hass, "number", "profile_contrast")
    assert hass.states.get(contrast).state == "0.5"
    curve = _eid(hass, "select", "profile_curve")
    await hass.services.async_call("select", "select_option",
                                   {"entity_id": curve, "option": "BT.2390"}, blocking=True)
    assert hass.states.get(contrast).state == "unavailable"


async def test_sensors(hass, box):
    await setup_entry(hass, box)
    assert hass.states.get(_eid(hass, "sensor", "status_input_format")).state == \
        "3840x2160 23.976 Hz YUV422 12-bit"
    assert hass.states.get(_eid(hass, "sensor", "status_hdr")).state == "PQ"
    assert hass.states.get(_eid(hass, "sensor", "status_dolby_vision")).state == "Off"
    assert hass.states.get(_eid(hass, "sensor", "status_frame_peak")).state == "812.3"
    assert hass.states.get(_eid(hass, "sensor", "status_source_peak")).state == "1000.0"
    la = hass.states.get(_eid(hass, "sensor", "status_lookahead"))
    assert la.state == "83" and la.attributes["frames"] == 2
    pd = hass.states.get(_eid(hass, "sensor", "status_picture_delay"))
    assert pd.state == "209" and pd.attributes["lookahead_ms"] == 83
    assert pd.attributes["lookahead_frames"] == 2 and pd.attributes["rate"] == 23.976
    assert hass.states.get(_eid(hass, "sensor", "status_processing")).state == "on"
    assert hass.states.get(_eid(hass, "sensor", "status_output_mode")).state == "3840x2160p24"
    sig = hass.states.get(_eid(hass, "sensor", "status_output_signal"))
    assert sig.state == "SDR" and sig.attributes["colorimetry"] == "BT2020"
    assert sig.attributes["depth"] == 10 and sig.attributes["frame_packing"] is False
    ar = hass.states.get(_eid(hass, "sensor", "status_aspect_ratio"))
    assert ar.state == "2.39" and ar.attributes["detection"] == "detected"
    assert ar.attributes["measured"] == 2.395 and ar.attributes["source"] == "input"
    avr = hass.states.get(_eid(hass, "sensor", "status_avr_lip_sync"))
    assert avr.state == "209" and avr.attributes["audio"] == "off"
    assert hass.states.get(_eid(hass, "sensor", "status_input_format")).attributes["max_cll"] == 1000

    # LLDV, then no input
    box.status["input"]["lldv"] = True
    coordinator = hass.config_entries.async_entries("symphonyvp")[0].runtime_data.coordinator
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(_eid(hass, "sensor", "status_dolby_vision")).state == "Low latency"
    box.status["input"] = {"present": False}
    box.status["engine_running"] = False
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(_eid(hass, "sensor", "status_input_format")).state == "No input"
    assert hass.states.get(_eid(hass, "sensor", "status_frame_peak")).state == "unknown"


async def test_buttons(hass, box):
    await setup_entry(hass, box)
    await hass.services.async_call("button", "press",
                                   {"entity_id": _eid(hass, "button", "button_compare")}, blocking=True)
    assert ("POST", "/api/compare", {"seconds": 30}) in box.requests
    await hass.services.async_call("button", "press",
                                   {"entity_id": _eid(hass, "button", "button_bypass")}, blocking=True)
    assert box.settings["processor"]["processing"] == "bypass"
    await hass.services.async_call("button", "press",
                                   {"entity_id": _eid(hass, "button", "button_bypass")}, blocking=True)
    assert box.settings["processor"]["processing"] == "on"
    await hass.services.async_call("button", "press",
                                   {"entity_id": _eid(hass, "button", "button_undo")}, blocking=True)
    assert "POST /api/undo" in box.calls
    await hass.services.async_call("button", "press",
                                   {"entity_id": _eid(hass, "button", "button_restart")}, blocking=True)
    assert "POST /api/reboot" in box.calls
    # nothing left to undo: the box's 409 is an error the user sees
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call("button", "press",
                                       {"entity_id": _eid(hass, "button", "button_undo")}, blocking=True)


async def test_osd_area_defined_once(hass, box):
    entry = await setup_entry(hass, box)
    assert box.osd_areas["homeassistant"]["anchor"] == "top"
    box.osd_areas["homeassistant"]["anchor"] = "bottom"      # the user moved it on the box
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert box.osd_areas["homeassistant"]["anchor"] == "bottom"


async def test_not_ready_when_unreachable(hass, box):
    box.fail = True
    from .conftest import make_entry
    entry = make_entry(box)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_new_schema_after_restart_reloads(hass, box):
    entry = await setup_entry(hass, box)
    await wait_for(lambda: entry.runtime_data.bridge.boot_id == box.boot_id)
    box.schema["processor"].append(
        {"key": "scaling", "group": "SCALING", "label": "Scaling", "type": "choice",
         "choices": [["auto", "Auto"], ["lanczos", "Lanczos"]], "default": "auto"})
    box.settings["processor"]["scaling"] = "auto"
    await box.restart()
    reg = er.async_get(hass)
    await wait_for(lambda: reg.async_get_entity_id(
        "select", "symphonyvp", "symphony-vp-test_processor_scaling") is not None)
    await hass.async_block_till_done()
    eid = reg.async_get_entity_id("select", "symphonyvp", "symphony-vp-test_processor_scaling")
    await wait_for(lambda: hass.states.get(eid) is not None and hass.states.get(eid).state == "Auto")
