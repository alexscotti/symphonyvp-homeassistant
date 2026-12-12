"""Config flow (zeroconf discovery or a host) and options flow (menu pages)."""

from __future__ import annotations

from typing import Any
import uuid

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    EntitySelector,
    EntitySelectorConfig,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
)
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .api import SymphonyVPClient, SymphonyVPError
from .const import (
    CONF_PAGE_ENTITIES,
    CONF_PAGE_ID,
    CONF_PAGE_TITLE,
    CONF_PAGES,
    DEFAULT_PORT,
    DOMAIN,
    MENU_DOMAINS,
)


def _unique_id(host: str) -> str:
    """symphony-vp-0.local. and symphony-vp-0 are the same box."""
    host = host.strip().rstrip(".").lower()
    return host.removesuffix(".local")


class SymphonyVPConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._host: str | None = None
        self._port = DEFAULT_PORT
        self._name: str | None = None

    async def _info(self, host: str, port: int) -> dict:
        client = SymphonyVPClient(async_get_clientsession(self.hass), host, port)
        return await client.info()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            port = user_input.get(CONF_PORT, DEFAULT_PORT)
            try:
                info = await self._info(host, port)
            except SymphonyVPError:
                errors["base"] = "cannot_connect"
            else:
                if not _api_ok(info.get("api_version")):
                    return self.async_abort(reason="unsupported_api")
                await self.async_set_unique_id(_unique_id(host))
                self._abort_if_unique_id_configured(updates={CONF_HOST: host, CONF_PORT: port})
                return self.async_create_entry(
                    title=f"SymphonyVP ({_unique_id(host)})",
                    data={CONF_HOST: host, CONF_PORT: port},
                )
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({
                vol.Required(CONF_HOST, default="symphony-vp-0.local"): str,
                vol.Optional(CONF_PORT, default=DEFAULT_PORT): vol.All(vol.Coerce(int), vol.Range(1, 65535)),
            }),
            errors=errors,
        )

    async def async_step_zeroconf(self, discovery_info: ZeroconfServiceInfo) -> ConfigFlowResult:
        if not _api_ok(discovery_info.properties.get("api", "1")):
            return self.async_abort(reason="unsupported_api")
        self._host = discovery_info.host
        self._port = discovery_info.port or DEFAULT_PORT
        self._name = _unique_id(discovery_info.hostname or discovery_info.host)
        await self.async_set_unique_id(self._name)
        self._abort_if_unique_id_configured(updates={CONF_HOST: self._host, CONF_PORT: self._port})
        try:
            await self._info(self._host, self._port)
        except SymphonyVPError:
            return self.async_abort(reason="cannot_connect")
        self.context["title_placeholders"] = {"name": self._name}
        return await self.async_step_zeroconf_confirm()

    async def async_step_zeroconf_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                title=f"SymphonyVP ({self._name})",
                data={CONF_HOST: self._host, CONF_PORT: self._port},
            )
        self._set_confirm_only()
        return self.async_show_form(
            step_id="zeroconf_confirm", description_placeholders={"name": self._name or ""}
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> SymphonyVPOptionsFlow:
        return SymphonyVPOptionsFlow()


def _api_ok(version: Any) -> bool:
    """This integration speaks API version 1."""
    try:
        return int(version) == 1
    except (TypeError, ValueError):
        return False


def _page_schema(title: str = "", entities: list[str] | None = None) -> vol.Schema:
    return vol.Schema({
        vol.Required(CONF_PAGE_TITLE, default=title): TextSelector(),
        vol.Required(CONF_PAGE_ENTITIES, default=entities or []): EntitySelector(
            EntitySelectorConfig(domain=list(MENU_DOMAINS), multiple=True, reorder=True)
        ),
    })


class SymphonyVPOptionsFlow(OptionsFlow):
    """Menu pages: each a title and an ordered list of entities."""

    def __init__(self) -> None:
        self._pages: list[dict] | None = None
        self._editing: str | None = None

    @property
    def pages(self) -> list[dict]:
        if self._pages is None:
            self._pages = [dict(p) for p in self.config_entry.options.get(CONF_PAGES) or []]
        return self._pages

    def _choose_schema(self) -> vol.Schema:
        return vol.Schema({
            vol.Required("page"): SelectSelector(SelectSelectorConfig(options=[
                SelectOptionDict(value=p[CONF_PAGE_ID], label=p[CONF_PAGE_TITLE]) for p in self.pages
            ]))
        })

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        options = ["add_page"]
        if self.pages:
            options += ["edit_page_select", "remove_page"]
        options.append("save")
        return self.async_show_menu(
            step_id="init",
            menu_options=options,
            description_placeholders={
                "pages": ", ".join(p[CONF_PAGE_TITLE] for p in self.pages) or "-"
            },
        )

    async def async_step_add_page(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            title = user_input[CONF_PAGE_TITLE].strip()
            if not title:
                errors[CONF_PAGE_TITLE] = "title_required"
            else:
                self.pages.append({
                    CONF_PAGE_ID: "p" + uuid.uuid4().hex[:8],
                    CONF_PAGE_TITLE: title,
                    CONF_PAGE_ENTITIES: list(user_input.get(CONF_PAGE_ENTITIES) or []),
                })
                return await self.async_step_init()
        return self.async_show_form(step_id="add_page", data_schema=_page_schema(), errors=errors)

    async def async_step_edit_page_select(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            self._editing = user_input["page"]
            return await self.async_step_edit_page()
        return self.async_show_form(step_id="edit_page_select", data_schema=self._choose_schema())

    async def async_step_edit_page(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        page = next((p for p in self.pages if p[CONF_PAGE_ID] == self._editing), None)
        if page is None:
            return await self.async_step_init()
        errors: dict[str, str] = {}
        if user_input is not None:
            title = user_input[CONF_PAGE_TITLE].strip()
            if not title:
                errors[CONF_PAGE_TITLE] = "title_required"
            else:
                page[CONF_PAGE_TITLE] = title
                page[CONF_PAGE_ENTITIES] = list(user_input.get(CONF_PAGE_ENTITIES) or [])
                return await self.async_step_init()
        return self.async_show_form(
            step_id="edit_page",
            data_schema=_page_schema(page[CONF_PAGE_TITLE], page[CONF_PAGE_ENTITIES]),
            errors=errors,
        )

    async def async_step_remove_page(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._pages = [p for p in self.pages if p[CONF_PAGE_ID] != user_input["page"]]
            return await self.async_step_init()
        return self.async_show_form(step_id="remove_page", data_schema=self._choose_schema())

    async def async_step_save(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_create_entry(data={CONF_PAGES: self.pages})
