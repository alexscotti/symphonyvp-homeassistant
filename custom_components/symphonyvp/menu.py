"""The menu bridge: Home Assistant entities as pages of the box's on-screen menu.

Owner "homeassistant" publishes one root page per configured page. The box sends
`change` and `action` events on a long poll (GET /api/events); a change becomes a
service call, and the page is PUT back with `ack` = the change's seq. A shown
entity whose state changes elsewhere is PUT again so the menu shows it at once.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import timedelta
import logging
import time
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT, STATE_UNAVAILABLE
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, State, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
import voluptuous as vol

from .api import SymphonyVPApiError, SymphonyVPClient, SymphonyVPError
from .const import (
    CONF_PAGE_ENTITIES,
    CONF_PAGE_ID,
    CONF_PAGE_TITLE,
    EVENT_KEY,
    EVENT_MENU_ACTION,
    EVENTS_TIMEOUT_S,
    LEASE_RENEW_S,
    LEASE_S,
    MENU_OWNER,
    PENDING_S,
    ROW_ACTION_DOMAINS,
    ROW_CHOICE_DOMAINS,
    ROW_NUMBER_DOMAINS,
    ROW_SWITCH_DOMAINS,
    STATE_WAIT_S,
)

_LOGGER = logging.getLogger(__name__)

ON_OFF = [{"value": "on", "label": "On"}, {"value": "off", "label": "Off"}]
ACTION_SERVICES = {
    "button": ("button", "press"),
    "input_button": ("input_button", "press"),
    "script": ("script", "turn_on"),
    "scene": ("scene", "turn_on"),
}


def box_lang(ha_language: str | None, langs: list[str] | None) -> str:
    """The page `lang` for HA's language: its primary subtag when the box draws it, else en.

    A box without `langs` in GET /api/menu (an older image) gets English.
    """
    if not langs or not ha_language:
        return "en"
    primary = ha_language.replace("_", "-").split("-")[0].lower()
    return primary if primary in langs else "en"


def _domain(entity_id: str) -> str:
    return entity_id.split(".", 1)[0]


def _num(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f


def entity_row(entity_id: str, state: State | None) -> dict[str, Any]:
    """The box's menu ROW for one entity (the plan's entity -> row table)."""
    domain = _domain(entity_id)
    label = state.name if state is not None else entity_id
    row: dict[str, Any] = {"id": entity_id, "label": label}
    if state is None or state.state == STATE_UNAVAILABLE:
        row.update(type="info", value=None, value_label="Unavailable", enabled=False)
        return row
    attrs = state.attributes
    unit = attrs.get(ATTR_UNIT_OF_MEASUREMENT)
    if domain in ROW_CHOICE_DOMAINS:
        options = [str(o) for o in attrs.get("options") or []]
        row.update(type="choice", value=state.state, value_label=state.state,
                   options=[{"value": o, "label": o} for o in options])
    elif domain in ROW_SWITCH_DOMAINS:
        row.update(type="choice", value=state.state,
                   value_label={"on": "On", "off": "Off"}.get(state.state, state.state),
                   options=ON_OFF)
    elif domain in ROW_NUMBER_DOMAINS:
        value = _num(state.state)
        row.update(type="number", value=value,
                   value_label=f"{state.state} {unit}" if unit else state.state)
        for src, dst in (("min", "min"), ("max", "max"), ("step", "step")):
            if _num(attrs.get(src)) is not None:
                row[dst] = _num(attrs.get(src))
        if unit:
            row["unit"] = unit
    elif domain in ROW_ACTION_DOMAINS:
        row.update(type="action")
    else:
        text = state.state
        if domain == "binary_sensor":
            text = {"on": "On", "off": "Off"}.get(text, text)
        row.update(type="info", value=state.state, value_label=f"{text} {unit}" if unit else text)
    return row


class MenuBridge:
    """Publishes pages, follows the box's events, applies changes and actions."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: SymphonyVPClient,
        events_client: SymphonyVPClient,
        pages: list[dict],
        on_boot_change: Callable[[], None] | None = None,
    ) -> None:
        self.hass = hass
        self.entry = entry
        self.client = client
        self.events_client = events_client
        self.pages: dict[str, dict] = {p[CONF_PAGE_ID]: p for p in pages}
        self._on_boot_change = on_boot_change
        self.boot_id: str | None = None
        self.seq = 0
        self.langs: list[str] | None = None
        self.menu_open = False
        self._handled: dict[str, int] = {}          # page -> newest change seq answered
        self._outstanding: dict[tuple[str, str], int] = {}  # (page, row) -> oldest unanswered seq
        self._pending: dict[tuple[str, str], tuple[Any, int]] = {}  # newest value per row
        self._appliers: dict[tuple[str, str], asyncio.Task] = {}
        self._message: dict[str, str] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._dirty: set[str] = set()
        self._publishers: dict[str, asyncio.Task] = {}
        self._waiters: dict[str, set[asyncio.Event]] = {}
        self._unsubs: list[Callable[[], None]] = []
        self._task: asyncio.Task | None = None
        self._connected = False

    # lifecycle
    @property
    def lang(self) -> str:
        return box_lang(self.hass.config.language, self.langs)

    def entity_ids(self) -> list[str]:
        out: list[str] = []
        for page in self.pages.values():
            for eid in page.get(CONF_PAGE_ENTITIES) or []:
                if eid not in out:
                    out.append(eid)
        return out

    async def async_start(self) -> None:
        if ids := self.entity_ids():
            self._unsubs.append(async_track_state_change_event(self.hass, ids, self._on_state))
        self._unsubs.append(
            async_track_time_interval(self.hass, self._renew, timedelta(seconds=LEASE_RENEW_S))
        )
        self._task = self.entry.async_create_background_task(
            self.hass, self._run(), f"symphonyvp events {self.client.host}"
        )

    async def async_stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        tasks = [t for t in (self._task, *self._appliers.values(), *self._publishers.values()) if t]
        for t in tasks:
            t.cancel()
        for t in tasks:
            try:
                await t
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
        if self.boot_id is not None and self.pages:
            try:
                async with asyncio.timeout(5):
                    await self.client.delete_pages(MENU_OWNER)
            except (SymphonyVPError, TimeoutError):
                pass

    # the event stream
    async def _run(self) -> None:
        backoff = 1.0
        while True:
            try:
                if self.boot_id is None:
                    await self._connect()
                r = await self.events_client.events(self.seq, self.boot_id, EVENTS_TIMEOUT_S)
                backoff = 1.0
                if r.get("boot_id") != self.boot_id:
                    _LOGGER.info("SymphonyVP %s restarted: republishing the menu", self.client.host)
                    self.boot_id = r.get("boot_id")
                    self.seq = r.get("seq") or 0
                    self._forget_box_state()
                    await self.publish_all()
                    if self._on_boot_change:
                        self._on_boot_change()
                    continue
                for ev in r.get("events") or []:
                    seq = ev.get("seq")
                    if isinstance(seq, int):
                        if seq <= self.seq:
                            continue
                        self.seq = seq
                    self._handle(ev)
                if isinstance(r.get("seq"), int) and r["seq"] > self.seq:
                    self.seq = r["seq"]
            except asyncio.CancelledError:
                raise
            except SymphonyVPApiError as err:
                self._lost()
                if err.status == 404:
                    _LOGGER.warning("SymphonyVP %s has no controller menu API (an older image?)",
                                    self.client.host)
                    await asyncio.sleep(300)
                    continue
                _LOGGER.debug("SymphonyVP events: %s", err)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30.0)
            except SymphonyVPError as err:
                if self._connected:
                    _LOGGER.warning("SymphonyVP %s: menu events lost (%s); retrying", self.client.host, err)
                self._lost()
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30.0)

    def _lost(self) -> None:
        # The box may have dropped our pages (lease) while away: connect afresh.
        self._connected = False
        self.boot_id = None

    async def _connect(self) -> None:
        m = await self.events_client.menu()
        boot_id = m.get("boot_id")
        if boot_id != self.boot_id:
            self._forget_box_state()
        self.boot_id = boot_id
        self.seq = m.get("seq") or 0
        self.langs = m.get("langs") if isinstance(m.get("langs"), list) else None
        self.menu_open = bool(m.get("open"))
        stale = [p for p in (m.get("owners") or {}).get(MENU_OWNER) or [] if p not in self.pages]
        for page_id in stale:
            await self.client.delete_pages(MENU_OWNER, page_id)
        await self.publish_all()
        self._connected = True

    def _forget_box_state(self) -> None:
        self._handled.clear()
        self._outstanding.clear()
        self._pending.clear()

    @callback
    def _handle(self, ev: dict) -> None:
        kind = ev.get("type") or ev.get("event")
        if kind == "key":
            self.hass.bus.async_fire(EVENT_KEY, {
                "entry_id": self.entry.entry_id,
                "host": self.client.host,
                "key": ev.get("key"),
                "source": ev.get("source"),
            })
        elif kind == "menu_opened":
            self.menu_open = True
        elif kind == "menu_closed":
            self.menu_open = False
        elif ev.get("owner") != MENU_OWNER or ev.get("page") not in self.pages:
            return
        elif kind == "change":
            self._queue_change(ev["page"], str(ev.get("row")), ev.get("value"), int(ev.get("seq") or 0))
        elif kind == "action":
            self.entry.async_create_background_task(
                self.hass, self._do_action(ev["page"], str(ev.get("row")), ev.get("seq")),
                "symphonyvp menu action",
            )
        elif kind == "door":
            # A door to a page of ours the box lacks: publish them again.
            self.entry.async_create_background_task(self.hass, self.publish_all(), "symphonyvp publish")

    # changes
    def _queue_change(self, page_id: str, row: str, value: Any, seq: int) -> None:
        key = (page_id, row)
        self._pending[key] = (value, seq)
        self._outstanding.setdefault(key, seq)
        if key not in self._appliers:
            self._appliers[key] = self.entry.async_create_background_task(
                self.hass, self._apply(key), "symphonyvp menu change"
            )

    async def _apply(self, key: tuple[str, str]) -> None:
        page_id, entity_id = key
        try:
            while key in self._pending:
                value, seq = self._pending.pop(key)
                message = None
                try:
                    if entity_id not in (self.pages[page_id].get(CONF_PAGE_ENTITIES) or []):
                        raise HomeAssistantError("not on this page")
                    wanted = await self._set_entity(entity_id, value)
                    if key not in self._pending:
                        await self._wait_state(entity_id, wanted, STATE_WAIT_S)
                except (HomeAssistantError, vol.Invalid, ValueError) as err:
                    state = self.hass.states.get(entity_id)
                    message = f"{state.name if state else entity_id}: {err}"
                if key in self._pending:
                    # A newer step arrived meanwhile: answer that one instead.
                    self._outstanding[key] = self._pending[key][1]
                    continue
                self._outstanding.pop(key, None)
                self._handled[page_id] = max(self._handled.get(page_id, 0), seq)
                if message:
                    self._message[page_id] = message
                else:
                    self._message.pop(page_id, None)
                await self._put_logged(page_id)
        finally:
            self._appliers.pop(key, None)

    async def _set_entity(self, entity_id: str, value: Any) -> Callable[[State], bool]:
        """Call the service for a change; answers a test for the state it should reach."""
        domain = _domain(entity_id)
        state = self.hass.states.get(entity_id)
        if state is None or state.state == STATE_UNAVAILABLE:
            raise HomeAssistantError("unavailable")
        if domain in ROW_CHOICE_DOMAINS:
            option = str(value)
            if option not in [str(o) for o in state.attributes.get("options") or []]:
                raise ValueError(f"{option!r} is not an option")
            await self._service(domain, "select_option", {"entity_id": entity_id, "option": option})
            return lambda s: s.state == option
        if domain in ROW_SWITCH_DOMAINS:
            on = str(value).lower() in ("on", "true", "1")
            await self._service(domain, "turn_on" if on else "turn_off", {"entity_id": entity_id})
            want = "on" if on else "off"
            return lambda s: s.state == want
        if domain in ROW_NUMBER_DOMAINS:
            number = _num(value)
            if number is None:
                raise ValueError(f"{value!r} is not a number")
            await self._service(domain, "set_value", {"entity_id": entity_id, "value": number})
            return lambda s: _num(s.state) is not None and abs(_num(s.state) - number) < 1e-9
        raise HomeAssistantError("cannot be changed")

    async def _service(self, domain: str, service: str, data: dict) -> None:
        await self.hass.services.async_call(domain, service, data, blocking=True)

    async def _wait_state(self, entity_id: str, reached: Callable[[State], bool], timeout: float) -> None:
        """Wait (bounded) for the entity to show the value: some integrations update later."""
        deadline = time.monotonic() + timeout
        while True:
            state = self.hass.states.get(entity_id)
            if state is not None and reached(state):
                return
            left = deadline - time.monotonic()
            if left <= 0:
                return
            ev = asyncio.Event()
            self._waiters.setdefault(entity_id, set()).add(ev)
            try:
                async with asyncio.timeout(left):
                    await ev.wait()
            except TimeoutError:
                return
            finally:
                self._waiters.get(entity_id, set()).discard(ev)

    # actions
    async def _do_action(self, page_id: str, entity_id: str, seq: Any) -> None:
        page = self.pages[page_id]
        self.hass.bus.async_fire(EVENT_MENU_ACTION, {
            "entry_id": self.entry.entry_id,
            "host": self.client.host,
            "page": page_id,
            "page_title": page.get(CONF_PAGE_TITLE),
            "entity_id": entity_id,
            "seq": seq,
        })
        if entity_id not in (page.get(CONF_PAGE_ENTITIES) or []):
            return
        svc = ACTION_SERVICES.get(_domain(entity_id))
        if svc is None:
            return
        try:
            await self._service(svc[0], svc[1], {"entity_id": entity_id})
        except (HomeAssistantError, vol.Invalid) as err:
            state = self.hass.states.get(entity_id)
            self._message[page_id] = f"{state.name if state else entity_id}: {err}"
            await self._put_logged(page_id)
            return
        if self._message.pop(page_id, None):
            await self._put_logged(page_id)

    # publishing
    def _ack(self, page_id: str) -> int | None:
        """The page's `ack`: the newest answered change, but never past one still in flight
        (an `ack` at or after a row's newest change makes the box take that row as sent)."""
        ack = self._handled.get(page_id)
        if ack is None:
            return None
        for (p, _), s in self._outstanding.items():
            if p == page_id:
                ack = min(ack, s - 1)
        return ack

    def build_page(self, page_id: str) -> dict[str, Any]:
        page = self.pages[page_id]
        body: dict[str, Any] = {
            "title": page.get(CONF_PAGE_TITLE) or page_id,
            "lang": self.lang,
            "root": True,
            "pending_s": PENDING_S,
            "rows": [entity_row(eid, self.hass.states.get(eid))
                     for eid in page.get(CONF_PAGE_ENTITIES) or []],
        }
        ack = self._ack(page_id)
        if ack is not None:
            body["ack"] = ack
        if msg := self._message.get(page_id):
            body["message"] = msg
        return body

    async def put_page(self, page_id: str) -> None:
        lock = self._locks.setdefault(page_id, asyncio.Lock())
        async with lock:
            await self.client.put_page(MENU_OWNER, page_id, self.build_page(page_id))

    async def _put_logged(self, page_id: str) -> None:
        try:
            await self.put_page(page_id)
        except SymphonyVPError as err:
            _LOGGER.debug("SymphonyVP: PUT page %s failed: %s", page_id, err)

    async def publish_all(self) -> None:
        for page_id in self.pages:
            await self.put_page(page_id)

    @callback
    def _on_state(self, event: Event[EventStateChangedData]) -> None:
        entity_id = event.data["entity_id"]
        for ev in self._waiters.get(entity_id, ()):
            ev.set()
        if self.boot_id is None:
            return
        for page_id, page in self.pages.items():
            if entity_id in (page.get(CONF_PAGE_ENTITIES) or []):
                self._request_put(page_id)

    @callback
    def _request_put(self, page_id: str) -> None:
        """PUT the page soon; several state changes at once make one PUT."""
        self._dirty.add(page_id)
        if page_id in self._publishers:
            return

        async def publish() -> None:
            try:
                while page_id in self._dirty:
                    self._dirty.discard(page_id)
                    await self._put_logged(page_id)
            finally:
                self._publishers.pop(page_id, None)

        self._publishers[page_id] = self.entry.async_create_background_task(
            self.hass, publish(), "symphonyvp page update"
        )

    async def _renew(self, _now: Any = None) -> None:
        if self.boot_id is None or not self.pages:
            return
        try:
            await self.client.lease(MENU_OWNER, LEASE_S)
        except SymphonyVPError as err:
            _LOGGER.debug("SymphonyVP: lease renewal failed: %s", err)

    # for the services
    def page_id_for(self, name: str) -> str | None:
        """A page by its id or title."""
        if name in self.pages:
            return name
        for page_id, page in self.pages.items():
            if (page.get(CONF_PAGE_TITLE) or "").casefold() == name.casefold():
                return page_id
        return None
