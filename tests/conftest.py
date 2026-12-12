"""Fixtures: a fake box and a set-up entry."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import time

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.symphonyvp.const import DOMAIN

from .fakebox import FakeBox


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture
async def box(socket_enabled):
    b = FakeBox()
    await b.start()
    yield b
    await b.stop()


async def wait_for(pred: Callable[[], bool], timeout: float = 5.0) -> None:
    """Wait for a condition the integration reaches by itself."""
    deadline = time.monotonic() + timeout
    while not pred():
        if time.monotonic() > deadline:
            raise AssertionError("condition not reached")
        await asyncio.sleep(0.02)


def make_entry(box: FakeBox, pages: list[dict] | None = None) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title="SymphonyVP (test)",
        unique_id="symphony-vp-test",
        data={"host": "127.0.0.1", "port": box.port},
        options={"pages": pages or []},
    )


async def setup_entry(hass, box: FakeBox, pages: list[dict] | None = None) -> MockConfigEntry:
    entry = make_entry(box, pages)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry
