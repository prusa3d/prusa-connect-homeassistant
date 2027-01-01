"""The 3D printer card: served by the integration, loaded without a dashboard resource."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from homeassistant.components.frontend import DATA_EXTRA_MODULE_URL, UrlManager
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.prusa_connect.card import FOLDER, SCRIPT
from custom_components.prusa_connect.const import CONF_CARD, CONF_INSTANCE_ID, DOMAIN

from .conftest import FakeClient

INTEGRATION = FOLDER.parent
MODELS = ("prusa_core_one", "default_printer")


@pytest.fixture
async def urls(hass: HomeAssistant) -> UrlManager:
    """What the frontend keeps of extra modules, without the frontend itself."""
    assert await async_setup_component(hass, "http", {})
    manager = UrlManager(lambda _change, _url: None, [])
    hass.data[DATA_EXTRA_MODULE_URL] = manager
    return manager


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_card_is_served_and_loaded(
    hass: HomeAssistant,
    urls: UrlManager,
    hass_client_no_auth: ClientSessionGenerator,
    config_entry: MockConfigEntry,
    mock_client: FakeClient,
) -> None:
    await _setup(hass, config_entry)
    (url,) = urls.urls
    assert re.fullmatch(r"/prusa_connect_frontend/[0-9a-f]{16}/prusa-connect-printer-card\.js", url)
    web = await hass_client_no_auth()
    answer = await web.get(url)
    assert answer.status == 200
    assert "javascript" in answer.headers["Content-Type"]
    assert "max-age" in answer.headers["Cache-Control"]
    for model in MODELS:
        response = await web.get(url.replace(SCRIPT, f"3d_models/{model}.glb"))
        assert (await response.read())[:4] == b"glTF"
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    assert not urls.urls


async def test_two_servers_share_the_card(
    hass: HomeAssistant, urls: UrlManager, config_entry: MockConfigEntry, mock_client: FakeClient
) -> None:
    await _setup(hass, config_entry)
    second = MockConfigEntry(domain=DOMAIN, data={**config_entry.data, CONF_INSTANCE_ID: "other"})
    await _setup(hass, second)
    assert len(urls.urls) == 1
    await hass.config_entries.async_unload(config_entry.entry_id)
    assert len(urls.urls) == 1
    await hass.config_entries.async_unload(second.entry_id)
    assert not urls.urls


async def test_card_switched_off(
    hass: HomeAssistant, urls: UrlManager, config_entry: MockConfigEntry, mock_client: FakeClient
) -> None:
    await _setup(
        hass, MockConfigEntry(domain=DOMAIN, data=dict(config_entry.data), options={CONF_CARD: False})
    )
    assert not urls.urls


def test_translations_are_complete() -> None:
    """Every language has every text, with the same placeholders."""

    def texts(name: str) -> dict[str, list[str]]:
        found: dict[str, list[str]] = {}

        def walk(node: dict[str, object], path: str) -> None:
            for key, value in node.items():
                if isinstance(value, dict):
                    walk(value, f"{path}/{key}")
                else:
                    found[f"{path}/{key}"] = sorted(re.findall(r"\{\w+\}", str(value)))

        walk(json.loads((INTEGRATION / name).read_text()), "")
        return found

    source = texts("strings.json")
    for language in ("cs", "de", "en"):
        assert texts(f"translations/{language}.json") == source


def test_card_knows_only_its_own_address() -> None:
    """The bundle asks this integration for the print file, under the address of the view."""
    script = Path(FOLDER / SCRIPT).read_text()
    assert "/api/prusa_connect/print_file/" in script
