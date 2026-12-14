"""A fake SymphonyVP: an aiohttp server with the endpoints the integration uses.

Its menu side follows PLAN_overlay_menus.md Part 1: pages and leases per owner,
an event ring with `seq`, `boot_id`, a long poll, and the pending/ack rule per row.
"""

from __future__ import annotations

import asyncio
import copy
import time
import uuid
from typing import Any

from aiohttp import web

from .boxrules import MENU_NAME, menu_page

SCHEMA = {
    "api_version": 1,
    "processor": [
        {"key": "processing", "group": "PROCESSING", "label": "Processing", "type": "choice",
         "choices": [["on", "On"], ["bypass", "Bypass"]], "default": "on"},
        {"key": "lookahead_unit", "group": "PROCESSING", "label": "Look-ahead In", "type": "choice",
         "choices": [["time", "Time"], ["frames", "Frames"]], "default": "time"},
        {"key": "lookahead_ms", "group": "PROCESSING", "label": "Look-ahead", "type": "choice",
         "unit": "ms", "choices": [[0, "Off"], [50, "50 ms"], [100, "100 ms"], [150, "150 ms"]],
         "default": 0, "when": {"lookahead_unit": "time"}},
        {"key": "lookahead", "group": "PROCESSING", "label": "Look-ahead", "type": "choice",
         "unit": "frames", "choices": [[0, "Off"], [2, "2 frames"], [4, "4 frames"]],
         "default": 0, "when": {"lookahead_unit": "frames"}},
        {"key": "audio_offset", "group": "AUDIO", "label": "Audio Offset", "type": "number",
         "unit": "ms", "min": -200, "max": 500, "step": 5, "default": 0},
    ],
    "profile": [
        {"key": "display_peak", "group": "DISPLAY", "label": "Display Peak", "type": "number",
         "unit": "nits", "min": 20, "max": 4000, "step": 1, "default": 200},
        {"key": "display_black", "group": "DISPLAY", "label": "Display Black", "type": "choice",
         "unit": "nits", "choices": [[0, "0"], [0.005, "0.005"], [0.01, "0.01"]], "default": 0.005},
        {"key": "curve", "group": "PICTURE", "label": "Curve", "type": "choice",
         "choices": [["spline", "Spline"], ["bt2390", "BT.2390"]], "default": "spline"},
        {"key": "contrast", "group": "PICTURE", "label": "Contrast", "type": "number",
         "min": 0, "max": 1, "step": 0.1, "default": 0.5, "when": {"curve": ["spline", "reinhard"]}},
        {"key": "brightness", "group": "PICTURE", "label": "Brightness", "type": "number",
         "unit": "EV", "min": -2, "max": 2, "step": 0.25, "default": 0},
    ],
    "groups": ["DISPLAY", "PICTURE"],
    "processor_groups": ["PROCESSING", "AUDIO"],
}


def _defaults(scope: str) -> dict:
    return {e["key"]: e["default"] for e in SCHEMA[scope]}


STATUS = {
    "api_version": 1, "version": "1.2.3", "processing": "on", "setting": "on", "compare_s": 0,
    "lookahead": {"frames": 2, "ms": 83}, "low_latency_s": 0,
    "audio": {"setting": "off", "picture_ms": 209, "delay_ms": 209},
    "input": {"present": True, "width": 3840, "height": 2160, "rate": 23.976,
              "colour_format": "YUV422", "depth": 12, "eotf": "PQ", "dolby_vision": False,
              "lldv": False, "max_cll": 1000, "max_fall": 400},
    "output": {"mode": "3840x2160p24", "colour_format": "RGB", "depth": 10, "signal": "SDR",
               "colorimetry": "BT2020", "frame_packing": False},
    "aspect": {"state": "detected", "ratio": 2.39, "measured": 2.395,
               "bars": {"top": 138, "bottom": 138, "left": 0, "right": 0},
               "frame": {"width": 1920, "height": 1080}, "source": "input", "since_s": 12.0},
    "engine_running": True,
    "engine": {"frame": 100, "fps": 23.9, "frame_peak_nits": 812.345, "source_peak_nits": 1000.0},
}


class FakeBox:
    def __init__(self, langs: list[str] | None = None) -> None:
        self.schema = copy.deepcopy(SCHEMA)
        self.settings = {
            "processor": _defaults("processor"),
            "profiles": [{"id": "p1", "name": "Projector", **_defaults("profile")},
                         {"id": "p2", "name": "TV", **_defaults("profile")}],
            "active_profile": "p1",
            "can_undo": False,
        }
        self.status = copy.deepcopy(STATUS)
        self.version = "1.2.3"
        self.langs = langs if langs is not None else ["en", "ru", "es", "zh", "ja"]
        self.osd_areas: dict[str, dict] = {}
        self.osd_shown: list[dict] = []
        self.requests: list[tuple[str, str, Any]] = []
        self.calls: list[str] = []
        self.fail = False          # every request answers 503
        self.has_menu_api = True
        self.refused: list[tuple[str, str, str]] = []   # PUTs the box answered 400
        self.refuse_pages: set[str] = set()
        self.menu_delay = 0.0      # open/close/key wait this long, as the box waits on vposd
        self._new_boot()
        self.runner: web.AppRunner | None = None
        self.port = 0

    # menu state
    def _new_boot(self) -> None:
        self.boot_id = uuid.uuid4().hex
        self.seq = 0
        self.events: list[dict] = []
        self.pages: dict[str, dict[str, dict]] = {}   # owner -> page -> body
        self.leases: dict[str, tuple[float, float]] = {}  # owner -> (renewed at, lease_s)
        self.puts: list[tuple[str, str, dict]] = []
        self.lease_calls: list[tuple[str, int]] = []
        self.open: tuple[str, str] | None = None
        self.menu_is_open = False
        self.keys: list[str] = []
        self.row_pending: dict[tuple[str, str, str], tuple[Any, int]] = {}  # newest change per row
        self.shown: dict[tuple[str, str, str], Any] = {}    # value the row shows
        self.cond = asyncio.Condition()

    async def restart(self) -> None:
        """A new vpapi start: new boot_id, no pages, seq from 0."""
        old = self.cond
        self._new_boot()
        async with old:
            old.notify_all()

    async def emit(self, **event: Any) -> dict:
        self.seq += 1
        event["seq"] = self.seq
        self.events.append(event)
        self.events = self.events[-256:]
        if event.get("type") == "change":
            key = (event["owner"], event["page"], event["row"])
            self.row_pending[key] = (event["value"], self.seq)
            self.shown[key] = event["value"]
        async with self.cond:
            self.cond.notify_all()
        return event

    async def user_change(self, owner: str, page: str, row: str, value: Any) -> dict:
        return await self.emit(type="change", owner=owner, page=page, row=row, value=value)

    def page(self, owner: str, page: str) -> dict | None:
        return self.pages.get(owner, {}).get(page)

    def row(self, owner: str, page: str, row_id: str) -> dict | None:
        body = self.page(owner, page)
        for r in (body or {}).get("rows") or []:
            if r.get("id") == row_id:
                return r
        return None

    def is_pending(self, owner: str, page: str, row: str) -> bool:
        return (owner, page, row) in self.row_pending

    # server
    async def start(self) -> None:
        app = web.Application(middlewares=[self._middleware])
        r = app.router
        r.add_get("/api/info", self.h_info)
        r.add_get("/api/schema", self.h_schema)
        r.add_get("/api/settings", self.h_settings)
        r.add_get("/api/status", self.h_status)
        r.add_patch("/api/profiles/{id}", self.h_patch_profile)
        r.add_patch("/api/processor", self.h_patch_processor)
        r.add_post("/api/active", self.h_active)
        r.add_post("/api/undo", self.h_undo)
        r.add_post("/api/compare", self.h_compare)
        r.add_post("/api/reboot", self.h_reboot)
        r.add_get("/api/osd", self.h_osd)
        r.add_put("/api/osd/areas/{name}", self.h_osd_area)
        r.add_post("/api/osd/show", self.h_osd_show)
        r.add_get("/api/menu", self.h_menu)
        r.add_put("/api/menu/pages/{owner}/{page}", self.h_put_page)
        r.add_delete("/api/menu/pages/{owner}", self.h_delete_pages)
        r.add_delete("/api/menu/pages/{owner}/{page}", self.h_delete_pages)
        r.add_post("/api/menu/lease/{owner}", self.h_lease)
        r.add_post("/api/menu/open", self.h_open)
        r.add_post("/api/menu/close", self.h_close)
        r.add_post("/api/menu/key", self.h_key)
        r.add_get("/api/events", self.h_events)
        self.runner = web.AppRunner(app, shutdown_timeout=0.1)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        self.port = site._server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        async with self.cond:
            self.cond.notify_all()
        if self.runner:
            await self.runner.cleanup()

    @web.middleware
    async def _middleware(self, request: web.Request, handler):
        body = None
        if request.can_read_body:
            try:
                body = await request.json()
            except ValueError:
                body = None
        request["body"] = body
        self.requests.append((request.method, request.path, body))
        self.calls.append(f"{request.method} {request.path}")
        if self.fail:
            raise web.HTTPServiceUnavailable()
        if request.path.startswith("/api/menu") or request.path == "/api/events":
            if not self.has_menu_api:
                return web.json_response({"error": "no such endpoint"}, status=404)
        return await handler(request)

    @staticmethod
    def _err(status: int, why: str) -> web.Response:
        return web.json_response({"error": why}, status=status)

    async def h_info(self, request):
        return web.json_response({"api_version": 1, "version": self.version,
                                  "model": "Fire TV Cube (3rd gen)"})

    async def h_schema(self, request):
        return web.json_response(self.schema)

    async def h_settings(self, request):
        return web.json_response(self.settings)

    async def h_status(self, request):
        return web.json_response(self.status)

    def _check(self, scope: str, values: dict) -> str | None:
        by_key = {e["key"]: e for e in self.schema[scope]}
        for k, v in values.items():
            if k == "name" and scope == "profile":
                continue
            e = by_key.get(k)
            if e is None:
                return f"unknown key {k}"
            if e["type"] == "choice" and v not in [c[0] for c in e["choices"]]:
                return f"{k}: bad value"
            if e["type"] == "number" and not (e["min"] <= v <= e["max"]):
                return f"{k}: out of range"
        return None

    async def h_patch_profile(self, request):
        prof = next((p for p in self.settings["profiles"] if p["id"] == request.match_info["id"]), None)
        if prof is None:
            return self._err(404, "no such profile")
        if why := self._check("profile", request["body"]):
            return self._err(400, why)
        prof.update(request["body"])
        self.settings["can_undo"] = True
        return web.json_response(self.settings)

    async def h_patch_processor(self, request):
        if why := self._check("processor", request["body"]):
            return self._err(400, why)
        self.settings["processor"].update(request["body"])
        self.settings["can_undo"] = True
        return web.json_response(self.settings)

    async def h_active(self, request):
        pid = request["body"].get("id")
        if pid not in [p["id"] for p in self.settings["profiles"]]:
            return self._err(404, "no such profile")
        self.settings["active_profile"] = pid
        return web.json_response(self.settings)

    async def h_undo(self, request):
        if not self.settings["can_undo"]:
            return self._err(409, "nothing to go back to")
        self.settings["can_undo"] = False
        return web.json_response(self.settings)

    async def h_compare(self, request):
        s = request["body"].get("seconds", 30)
        self.status["compare_s"] = s
        self.status["processing"] = "bypass" if s else "on"
        return web.json_response({"processing": self.status["processing"], "setting": "on", "compare_s": s})

    async def h_reboot(self, request):
        return web.json_response({}, status=202)

    def _osd_view(self):
        return {"areas": [{"name": n, **a} for n, a in self.osd_areas.items()], "showing": {},
                "anchors": ["top-left", "top"]}

    async def h_osd(self, request):
        return web.json_response(self._osd_view())

    async def h_osd_area(self, request):
        self.osd_areas.setdefault(request.match_info["name"], {}).update(request["body"])
        return web.json_response(self._osd_view())

    async def h_osd_show(self, request):
        body = request["body"]
        if body.get("area") not in self.osd_areas:
            return self._err(400, "no such area")
        self.osd_shown.append(body)
        return web.json_response(self._osd_view())

    # menu
    def _renew(self, owner: str, lease_s: float | None = None) -> None:
        old = self.leases.get(owner, (0, 60))[1]
        self.leases[owner] = (time.monotonic(), lease_s or old)

    async def h_menu(self, request):
        out = {"boot_id": self.boot_id, "seq": self.seq, "open": self.menu_is_open,
               "owner": self.open[0] if self.open else None,
               "page": self.open[1] if self.open else None,
               "owners": {o: list(p) for o, p in self.pages.items() if p}}
        if self.langs:
            out["langs"] = self.langs
        return web.json_response(out)

    async def h_put_page(self, request):
        owner, page = request.match_info["owner"], request.match_info["page"]
        body = request["body"]
        if not MENU_NAME.fullmatch(owner):
            return self._err(400, "owner: 1-64 of A-Z a-z 0-9 _ . -")
        try:
            menu_page(page, body)
        except ValueError as err:
            self.refused.append((owner, page, str(err)))
            return self._err(400, str(err))
        if page in self.refuse_pages:
            self.refused.append((owner, page, "refused by the test"))
            return self._err(400, "refused by the test")
        self.pages.setdefault(owner, {})[page] = body
        self.puts.append((owner, page, body))
        self._renew(owner)
        ack = body.get("ack")
        for r in body["rows"]:
            key = (owner, page, r.get("id"))
            if key in self.row_pending:
                if ack is not None and ack >= self.row_pending[key][1]:
                    del self.row_pending[key]
                    self.shown[key] = r.get("value")
            else:
                self.shown[key] = r.get("value")
        return web.json_response({})

    async def h_delete_pages(self, request):
        owner, page = request.match_info["owner"], request.match_info.get("page")
        if page is None:
            self.pages.pop(owner, None)
        else:
            self.pages.get(owner, {}).pop(page, None)
        return web.json_response({})

    async def h_lease(self, request):
        owner = request.match_info["owner"]
        lease_s = (request["body"] or {}).get("lease_s", 60)
        self.lease_calls.append((owner, lease_s))
        self._renew(owner, lease_s)
        return web.json_response({})

    async def h_open(self, request):
        await asyncio.sleep(self.menu_delay)
        body = request["body"] or {}
        if body.get("owner"):
            if self.page(body["owner"], body.get("page")) is None:
                return self._err(404, "no such page")
            self.open = (body["owner"], body["page"])
        else:
            self.open = None
        self.menu_is_open = True
        await self.emit(type="menu_opened", owner=body.get("owner"), page=body.get("page"))
        return web.json_response({})

    async def h_close(self, request):
        await asyncio.sleep(self.menu_delay)
        self.menu_is_open = False
        self.open = None
        await self.emit(type="menu_closed", reason="api")
        return web.json_response({})

    async def h_key(self, request):
        await asyncio.sleep(self.menu_delay)
        key = (request["body"] or {}).get("key")
        self.keys.append(key)
        if not self.menu_is_open:
            return self._err(409, "the menu is closed")
        return web.json_response({"used": True})

    async def h_events(self, request):
        q = request.query
        since = int(q.get("since", 0))
        timeout = min(float(q.get("timeout", 30)), 60)
        if q.get("boot_id") != self.boot_id:
            return web.json_response({"boot_id": self.boot_id, "seq": self.seq, "events": []})
        boot = self.boot_id
        cond = self.cond
        deadline = time.monotonic() + timeout

        def newer():
            return [e for e in self.events if e["seq"] > since]

        async with cond:
            while not newer() and boot == self.boot_id:
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                try:
                    await asyncio.wait_for(cond.wait(), left)
                except TimeoutError:
                    break
        if boot != self.boot_id:
            return web.json_response({"boot_id": self.boot_id, "seq": self.seq, "events": []})
        return web.json_response({"boot_id": self.boot_id, "seq": self.seq, "events": newer()})
