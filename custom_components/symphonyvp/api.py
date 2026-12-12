"""A small client for the SymphonyVP HTTP API (docs/api.md in symphonyvp)."""

from __future__ import annotations

import asyncio
from typing import Any
from urllib.parse import quote

import aiohttp


class SymphonyVPError(Exception):
    """The box could not be reached or answered with an error."""


class SymphonyVPConnectionError(SymphonyVPError):
    """The box could not be reached."""


class SymphonyVPApiError(SymphonyVPError):
    """The box answered with an HTTP error."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(f"{status}: {message}")
        self.status = status
        self.message = message


def base_url(host: str, port: int) -> str:
    """The box's base URL; an IPv6 literal goes in brackets."""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"http://{host}" if port == 80 else f"http://{host}:{port}"


# /api/menu/open, /close and /key wait on the box's menu process (up to ~2.5 s).
MENU_CALL_TIMEOUT_S = 6


class SymphonyVPClient:
    """Calls one box. Every method answers the box's JSON."""

    def __init__(self, session: aiohttp.ClientSession, host: str, port: int = 80) -> None:
        self._session = session
        self.host = host
        self.port = port
        self.url = base_url(host, port)

    async def request(
        self,
        method: str,
        path: str,
        body: Any = None,
        params: dict[str, Any] | None = None,
        timeout: float = 10,
    ) -> Any:
        """One call; raises SymphonyVPApiError for 4xx/5xx."""
        try:
            async with self._session.request(
                method,
                self.url + path,
                json=body,
                params=params,
                timeout=aiohttp.ClientTimeout(total=timeout),
            ) as resp:
                try:
                    data = await resp.json(content_type=None)
                except ValueError:
                    data = None
                if resp.status >= 400:
                    msg = data.get("error") if isinstance(data, dict) else None
                    raise SymphonyVPApiError(resp.status, msg or resp.reason or "error")
                return data
        except SymphonyVPApiError:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as err:
            raise SymphonyVPConnectionError(str(err) or type(err).__name__) from err

    # reading
    async def info(self) -> dict:
        return await self.request("GET", "/api/info")

    async def schema(self) -> dict:
        return await self.request("GET", "/api/schema")

    async def settings(self) -> dict:
        return await self.request("GET", "/api/settings")

    async def status(self) -> dict:
        return await self.request("GET", "/api/status")

    # changing; each answers the new /api/settings
    async def patch_profile(self, profile_id: str, values: dict) -> dict:
        return await self.request("PATCH", f"/api/profiles/{quote(profile_id, safe='')}", values)

    async def patch_processor(self, values: dict) -> dict:
        return await self.request("PATCH", "/api/processor", values)

    async def set_active(self, profile_id: str) -> dict:
        return await self.request("POST", "/api/active", {"id": profile_id})

    async def undo(self) -> dict:
        return await self.request("POST", "/api/undo", {})

    async def compare(self, seconds: int = 30) -> dict:
        return await self.request("POST", "/api/compare", {"seconds": seconds})

    async def reboot(self) -> Any:
        return await self.request("POST", "/api/reboot", {})

    # on-screen messages
    async def osd(self) -> dict:
        return await self.request("GET", "/api/osd")

    async def put_osd_area(self, name: str, fields: dict) -> dict:
        return await self.request("PUT", f"/api/osd/areas/{quote(name, safe='')}", fields)

    async def osd_show(self, area: str, text: str, seconds: float | None = None) -> dict:
        body: dict[str, Any] = {"area": area, "text": text}
        if seconds is not None:
            body["seconds"] = seconds
        return await self.request("POST", "/api/osd/show", body)

    # controller menus
    async def menu(self) -> dict:
        return await self.request("GET", "/api/menu")

    async def put_page(self, owner: str, page: str, body: dict) -> Any:
        return await self.request(
            "PUT", f"/api/menu/pages/{quote(owner, safe='')}/{quote(page, safe='')}", body
        )

    async def delete_pages(self, owner: str, page: str | None = None) -> Any:
        path = f"/api/menu/pages/{quote(owner, safe='')}"
        if page is not None:
            path += f"/{quote(page, safe='')}"
        return await self.request("DELETE", path)

    async def lease(self, owner: str, lease_s: int) -> Any:
        return await self.request("POST", f"/api/menu/lease/{quote(owner, safe='')}", {"lease_s": lease_s})

    async def menu_open(self, owner: str | None = None, page: str | None = None) -> Any:
        body = {"owner": owner, "page": page} if owner and page else {}
        return await self.request("POST", "/api/menu/open", body, timeout=MENU_CALL_TIMEOUT_S)

    async def menu_close(self) -> Any:
        return await self.request("POST", "/api/menu/close", {}, timeout=MENU_CALL_TIMEOUT_S)

    async def menu_key(self, key: str) -> bool:
        """Answers whether the open menu took the key (False: the menu is closed)."""
        try:
            data = await self.request("POST", "/api/menu/key", {"key": key},
                                      timeout=MENU_CALL_TIMEOUT_S)
        except SymphonyVPApiError as err:
            if err.status == 409:
                return False
            raise
        return bool(isinstance(data, dict) and data.get("used"))

    async def events(self, since: int, boot_id: str, timeout: int) -> dict:
        return await self.request(
            "GET",
            "/api/events",
            params={"since": since, "boot_id": boot_id, "timeout": timeout},
            timeout=timeout + 15,
        )
