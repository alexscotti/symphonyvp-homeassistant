"""Sensors: readings from GET /api/status."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorEntityDescription, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import SymphonyVPEntity

NITS = "nits"


def _input(s: dict) -> dict | None:
    inp = s.get("input")
    return inp if isinstance(inp, dict) and inp.get("present") else None


def _engine(s: dict) -> dict | None:
    eng = s.get("engine")
    return eng if s.get("engine_running") and isinstance(eng, dict) else None


def input_format(s: dict) -> str | None:
    """'3840x2160 23.976 Hz YUV422 12-bit', or 'No input'."""
    inp = _input(s)
    if inp is None:
        return "No input"
    parts = []
    if inp.get("width") and inp.get("height"):
        parts.append(f"{inp['width']}x{inp['height']}")
    if inp.get("rate"):
        parts.append(f"{inp['rate']:g} Hz" if isinstance(inp["rate"], (int, float)) else f"{inp['rate']} Hz")
    if inp.get("colour_format"):
        parts.append(str(inp["colour_format"]))
    if inp.get("depth"):
        parts.append(f"{inp['depth']}-bit")
    return " ".join(parts) or "Present"


def dolby_vision(s: dict) -> str | None:
    inp = _input(s)
    if inp is None:
        return None
    if inp.get("lldv"):
        return "Low latency"
    if inp.get("dolby_vision"):
        return "On"
    return "Off"


def hdr(s: dict) -> str | None:
    inp = _input(s)
    return inp.get("eotf") if inp else None


def _eng(field: str) -> Callable[[dict], Any]:
    def get(s: dict) -> Any:
        eng = _engine(s)
        return eng.get(field) if eng else None

    return get


def _lookahead_ms(s: dict) -> Any:
    la = s.get("lookahead")
    return la.get("ms") if isinstance(la, dict) else None


def _picture_ms(s: dict) -> Any:
    au = s.get("audio")
    return au.get("picture_ms") if isinstance(au, dict) else None


def _picture_attrs(s: dict) -> dict:
    la = s.get("lookahead") if isinstance(s.get("lookahead"), dict) else {}
    inp = s.get("input") if isinstance(s.get("input"), dict) else {}
    return {"lookahead_ms": la.get("ms"), "lookahead_frames": la.get("frames"), "rate": inp.get("rate"),
            "audio": _audio(s).get("setting")}


def _audio(s: dict) -> dict:
    au = s.get("audio")
    return au if isinstance(au, dict) else {}


def avr_lip_sync(s: dict) -> Any:
    """What an AVR's lip sync is set to: 0 while the box carries the sound (Audio
    on: it holds the sound back itself), else the box's `delay_ms` (the picture's
    delay plus the Audio Offset, no less than 0)."""
    au = _audio(s)
    if au.get("setting") == "on":
        return 0
    return au.get("delay_ms")


def _avr_attrs(s: dict) -> dict:
    au = _audio(s)
    return {"audio": au.get("setting"), "picture_ms": au.get("picture_ms")}


def _aspect(s: dict) -> dict:
    a = s.get("aspect")
    return a if isinstance(a, dict) else {}


def aspect_ratio(s: dict) -> Any:
    """The standard film ratio the box found from the black bars (2.39, say);
    unknown while it searches, or with no input or none to find."""
    a = _aspect(s)
    return a.get("ratio") if a.get("state") == "detected" else None


def _aspect_attrs(s: dict) -> dict:
    a = _aspect(s)
    # not since_s: it changes on every poll and would fill the history
    keys = ("state", "measured", "bars", "source")
    return {("detection" if k == "state" else k): a[k] for k in keys if k in a}


def _output(s: dict) -> dict:
    out = s.get("output")
    return out if isinstance(out, dict) else {}


def _output_mode(s: dict) -> Any:
    return _output(s).get("mode")


def _output_signal(s: dict) -> Any:
    return _output(s).get("signal")


def _output_attrs(s: dict) -> dict:
    out = _output(s)
    keys = ("colour_format", "depth", "colorimetry", "frame_packing")
    return {k: out[k] for k in keys if k in out}


def _input_attrs(s: dict) -> dict:
    inp = s.get("input")
    if not isinstance(inp, dict):
        return {}
    keys = ("width", "height", "rate", "colour_format", "depth", "eotf", "max_cll", "max_fall",
            "mastering_peak", "mastering_black", "lldv_target_nits", "dolby_vision_picture")
    return {k: inp[k] for k in keys if k in inp}


def _lookahead_attrs(s: dict) -> dict:
    la = s.get("lookahead")
    return {"frames": la.get("frames")} if isinstance(la, dict) else {}


@dataclass(frozen=True, kw_only=True)
class StatusSensorDescription(SensorEntityDescription):
    value_fn: Callable[[dict], Any]
    attrs_fn: Callable[[dict], dict] | None = None


SENSORS: tuple[StatusSensorDescription, ...] = (
    StatusSensorDescription(key="input_format", translation_key="input_format",
                            value_fn=input_format, attrs_fn=_input_attrs),
    StatusSensorDescription(key="hdr", translation_key="hdr", value_fn=hdr),
    StatusSensorDescription(key="dolby_vision", translation_key="dolby_vision", value_fn=dolby_vision),
    StatusSensorDescription(key="frame_peak", translation_key="frame_peak",
                            native_unit_of_measurement=NITS, state_class=SensorStateClass.MEASUREMENT,
                            value_fn=_eng("frame_peak_nits")),
    StatusSensorDescription(key="source_peak", translation_key="source_peak",
                            native_unit_of_measurement=NITS, state_class=SensorStateClass.MEASUREMENT,
                            value_fn=_eng("source_peak_nits")),
    StatusSensorDescription(key="lookahead", translation_key="lookahead",
                            native_unit_of_measurement=UnitOfTime.MILLISECONDS,
                            value_fn=_lookahead_ms, attrs_fn=_lookahead_attrs),
    # The whole delay of the picture (look-ahead and the box's own frames): an
    # AVR's lip sync setting when the sound does not go through the box.
    StatusSensorDescription(key="picture_delay", translation_key="picture_delay",
                            native_unit_of_measurement=UnitOfTime.MILLISECONDS,
                            value_fn=_picture_ms, attrs_fn=_picture_attrs),
    # The AVR's lip sync setting itself: 0 when the box carries the sound.
    StatusSensorDescription(key="avr_lip_sync", translation_key="avr_lip_sync",
                            native_unit_of_measurement=UnitOfTime.MILLISECONDS,
                            value_fn=avr_lip_sync, attrs_fn=_avr_attrs),
    StatusSensorDescription(key="processing", translation_key="processing",
                            value_fn=lambda s: s.get("processing")),
    StatusSensorDescription(key="output_mode", translation_key="output_mode", value_fn=_output_mode),
    # Reported only (SymphonyVP 0.9.0): the box's Screen uses the ratio a controller sets.
    StatusSensorDescription(key="aspect_ratio", translation_key="aspect_ratio",
                            value_fn=aspect_ratio, attrs_fn=_aspect_attrs),
    # SDR or the HDR one, as the transmitter sends it: for a display's picture mode.
    StatusSensorDescription(key="output_signal", translation_key="output_signal",
                            value_fn=_output_signal, attrs_fn=_output_attrs),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data.coordinator
    async_add_entities(StatusSensor(coordinator, d) for d in SENSORS)


class StatusSensor(SymphonyVPEntity, SensorEntity):
    entity_description: StatusSensorDescription

    def __init__(self, coordinator, description: StatusSensorDescription) -> None:
        super().__init__(coordinator, f"status_{description.key}")
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        v = self.entity_description.value_fn(self.coordinator.status)
        if isinstance(v, float) and self.native_unit_of_measurement == NITS:
            return round(v, 1)
        return v

    @property
    def extra_state_attributes(self) -> dict | None:
        fn = self.entity_description.attrs_fn
        return fn(self.coordinator.status) if fn else None
