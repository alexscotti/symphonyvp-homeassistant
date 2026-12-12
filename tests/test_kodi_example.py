"""The README's Kodi example (examples/kodi_setting.yaml) with a stand-in kodi.call_method."""

from __future__ import annotations

from pathlib import Path

import yaml

from homeassistant.core import ServiceCall
from homeassistant.setup import async_setup_component

from .conftest import setup_entry, wait_for

EXAMPLE = Path(__file__).parent.parent / "examples" / "kodi_setting.yaml"
SELECT = "select.kodi_sync_to_display"


async def test_kodi_setting_on_the_menu(hass, box):
    kodi = {"videoplayer.usedisplayasclock": True}
    calls = []

    async def call_method(call: ServiceCall) -> None:
        # As the Kodi integration does: the call's other fields are the method's
        # params, and a dict result comes back as a kodi_call_method_result event.
        params = {k: v for k, v in call.data.items() if k not in ("entity_id", "method")}
        calls.append((call.data["method"], params))
        if call.data["method"] == "Settings.SetSettingValue":
            kodi[params["setting"]] = params["value"]
            return
        hass.bus.async_fire("kodi_call_method_result", {
            "entity_id": "media_player.kodi", "result": {"value": kodi[params["setting"]]},
            "result_ok": True, "input": {"method": call.data["method"], "params": params}})

    hass.services.async_register("kodi", "call_method", call_method)
    config = yaml.safe_load(EXAMPLE.read_text())
    assert await async_setup_component(hass, "template", {"template": config["template"]})
    assert await async_setup_component(hass, "automation", {"automation": config["automation"]})
    await hass.async_block_till_done()
    # the automation reads it at start
    await hass.services.async_call("automation", "trigger",
                                   {"entity_id": "automation.read_the_kodi_setting_for_the_symphonyvp_menu"},
                                   blocking=True)
    await wait_for(lambda: hass.states.get(SELECT).state == "On")

    entry = await setup_entry(hass, box, [{"id": "kodi", "title": "Kodi", "entities": [SELECT]}])
    await wait_for(lambda: box.page("homeassistant", "kodi") is not None)
    row = box.row("homeassistant", "kodi", SELECT)
    assert row["type"] == "choice" and row["value"] == "On"
    assert [o["value"] for o in row["options"]] == ["On", "Off"]

    ev = await box.user_change("homeassistant", "kodi", SELECT, "Off")
    await wait_for(lambda: box.page("homeassistant", "kodi").get("ack") == ev["seq"])
    assert kodi["videoplayer.usedisplayasclock"] is False
    assert box.row("homeassistant", "kodi", SELECT)["value"] == "Off"
    assert ("Settings.SetSettingValue", {"setting": "videoplayer.usedisplayasclock", "value": False}) in calls
    await hass.config_entries.async_unload(entry.entry_id)


def test_readme_shows_the_tested_example():
    readme = (Path(__file__).parent.parent / "README.md").read_text()
    block = readme.split("### A Kodi setting on the menu", 1)[1].split("```yaml", 1)[1].split("```", 1)[0]
    assert yaml.safe_load(block) == yaml.safe_load(EXAMPLE.read_text())
