"""The print files: fetching, keeping, serving, and the entities that report on them."""

from __future__ import annotations

import asyncio
import os
from datetime import timedelta
from http import HTTPStatus
from pathlib import Path
from types import SimpleNamespace

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.prusa_connect import print_files as module
from custom_components.prusa_connect.const import CONF_PRINT_FILES, DOMAIN, PRINT_FILE_FOLDER
from custom_components.prusa_connect.library import (
    CannotConnectError,
    DeviceJobs,
    PrintJob,
    SlicerLink,
    StorageEntry,
)
from custom_components.prusa_connect.print_files import Store, base_name, pick_file

from .conftest import CORE_ONE, INSTANCE, XL, FakeClient

FILE = "sensor.coreone_demo_01_print_file"
SLICER = "sensor.coreone_demo_01_last_used_by_prusaslicer"
KEEP = "binary_sensor.coreone_demo_01_save_to_storage"


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _first_check(entry: MockConfigEntry) -> None:
    """The first look at the server runs in the background, for a large file."""
    files = module.print_files(entry.runtime_data)
    assert files
    async with asyncio.timeout(5):
        while len(files.status) < len(entry.runtime_data.data.devices):  # noqa: ASYNC110 - nothing to wait for
            await asyncio.sleep(0.01)


async def _next_check(hass: HomeAssistant) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=61))
    await hass.async_block_till_done()


def _url(hass: HomeAssistant, printer: str = CORE_ONE) -> str:
    device = dr.async_get(hass).async_get_device({(DOMAIN, f"{INSTANCE}:{printer}")})
    assert device
    return f"/api/prusa_connect/print_file/{device.id}"


def _copies(tmp_path: Path) -> list[bytes]:
    return [p.read_bytes() for p in (tmp_path / PRINT_FILE_FOLDER).iterdir()]


def test_base_name() -> None:
    assert base_name("/usb/Part[12].BGCODE") == "part.bgcode"
    assert base_name("a\\b.gcode") == "b.gcode"
    assert base_name("a[1]b.gcode") == "a[1]b.gcode"


def test_pick_file() -> None:
    files = [
        StorageEntry("a.bgcode", "a.bgcode", size=5, modified="1"),
        StorageEntry("a[1].bgcode", "a[1].bgcode", size=7, modified="2"),
        StorageEntry("b.bgcode", "b.bgcode", size=7, modified="3"),
    ]

    def pick(name: str, size: int | None = None) -> str | None:
        found = pick_file(PrintJob(name, "", size), files)
        return found.name if found else None

    assert pick("a.bgcode", 7) == "a[1].bgcode"
    assert pick("A.bgcode") == "a.bgcode"
    assert pick("a[2].bgcode", 5) == "a.bgcode"
    # Another size is another part: rather none than a wrong one.
    assert pick("a.bgcode", 9) is None
    assert pick("c.bgcode") is None


def test_store_drops_the_oldest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "PRINT_FILE_MAX_COUNT", 2)
    for age in range(4):
        path = tmp_path / f"{age}.print"
        path.write_bytes(b"x")
        os.utime(path, (1_000_000 - age, 1_000_000 - age))
    old = tmp_path / "1.x.part"
    old.touch()
    os.utime(old, (0, 0))
    (tmp_path / "2.x.part").touch()
    Store(tmp_path).clean_up()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["0.print", "1.print", "2.x.part"]


async def test_running_print_is_copied_once(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_client: FakeClient, tmp_path: Path
) -> None:
    mock_client.store_file(CORE_ONE)
    mock_client.links[CORE_ONE] = SlicerLink(
        "http://x/", keep=True, storage="local", folder="prints", seen_at="2026-12-31T10:00:00Z"
    )
    await _setup(hass, config_entry)
    await _first_check(config_entry)
    assert _copies(tmp_path) == [b"GCDE-part"]
    state = hass.states.get(FILE)
    assert state
    assert state.state == "stored"
    assert state.attributes["file_name"] == "part.bgcode"
    keep = hass.states.get(KEEP)
    assert keep
    assert keep.state == "on"
    assert keep.attributes["storage"] == "local/prints"
    slicer = hass.states.get(SLICER)
    assert slicer
    assert slicer.state == "2026-12-31T10:00:00+00:00"
    assert slicer.attributes["address"] == "http://x/"
    await _next_check(hass)
    assert mock_client.downloads == [("local", "prints/part.bgcode")]


async def test_missing_file_is_searched_less_and_less(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: FakeClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = 1000.0
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: clock))
    mock_client.jobs_data[CORE_ONE] = DeviceJobs(PrintJob("gone.gcode", "", 5))
    mock_client.files = {("local", ""): []}
    await _setup(hass, config_entry)
    await _first_check(config_entry)
    state = hass.states.get(FILE)
    assert state
    assert state.state == "missing"
    assert mock_client.listings == 1
    files = module.print_files(config_entry.runtime_data)
    assert files
    for clock, listings in ((1029.0, 1), (1031.0, 2), (1080.0, 2), (1092.0, 3)):  # noqa: B007 - read by the lambda
        await files.refresh()
        assert mock_client.listings == listings


async def test_incomplete_download_is_not_kept(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_client: FakeClient, tmp_path: Path
) -> None:
    mock_client.store_file(CORE_ONE)
    mock_client.contents["local", "prints/part.bgcode"] = b"GCDE"
    await _setup(hass, config_entry)
    await _first_check(config_entry)
    state = hass.states.get(FILE)
    assert state
    assert state.state == "failed"
    assert _copies(tmp_path) == []


async def test_view(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    hass_client_no_auth: ClientSessionGenerator,
    config_entry: MockConfigEntry,
    mock_client: FakeClient,
) -> None:
    assert await async_setup_component(hass, "http", {})
    mock_client.store_file(CORE_ONE)
    await _setup(hass, config_entry)
    url = _url(hass)
    assert (await (await hass_client_no_auth()).get(url)).status == HTTPStatus.UNAUTHORIZED
    web = await hass_client()
    answer = await web.get(url, params={"name": "part[1].bgcode"})
    assert answer.status == HTTPStatus.OK
    assert await answer.read() == b"GCDE-part"

    async def code(where: str, **params: str) -> tuple[int, str]:
        response = await web.get(where, params=params)
        return response.status, (await response.json())["code"]

    assert await code(url, name="other.bgcode") == (404, "other_print")
    assert await code("/api/prusa_connect/print_file/nothing") == (404, "no_printer")
    assert await code(_url(hass, XL)) == (404, "other_print")
    mock_client.jobs_data[XL] = DeviceJobs(last=PrintJob("old.gcode", ""))
    assert await code(_url(hass, XL)) == (404, "not_stored")
    mock_client.error = CannotConnectError("away")
    assert await code(url) == (502, "server")


async def test_switched_off(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    config_entry: MockConfigEntry,
    mock_client: FakeClient,
    tmp_path: Path,
) -> None:
    assert await async_setup_component(hass, "http", {})
    mock_client.store_file(CORE_ONE)
    entry = MockConfigEntry(
        domain=DOMAIN, title="Workshop", data=dict(config_entry.data), options={CONF_PRINT_FILES: False}
    )
    await _setup(hass, entry)
    assert hass.states.get(FILE) is None
    assert not (tmp_path / PRINT_FILE_FOLDER).exists()
    answer = await (await hass_client()).get(_url(hass))
    assert (await answer.json())["code"] == "disabled"
