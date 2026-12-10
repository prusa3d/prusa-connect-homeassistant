"""The print history: the last print sensor and when its history is read."""

from __future__ import annotations

import copy

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.prusa_connect.const import DOMAIN
from custom_components.prusa_connect.library import CannotConnectError, NotFoundError, StreamConnected

from .conftest import CORE_ONE, INSTANCE, XL, FakeClient
from .helpers import event, flush


def _entity_id(hass: HomeAssistant, device_id: str, key: str, platform: str = "sensor") -> str | None:
    return er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"{INSTANCE}:{device_id}:{key}")


def _last_print(hass: HomeAssistant, device_id: str) -> State:
    entity_id = _entity_id(hass, device_id, "last_print")
    assert entity_id is not None
    state = hass.states.get(entity_id)
    assert state is not None
    return state


async def test_last_print(hass: HomeAssistant, setup_integration: MockConfigEntry) -> None:
    state = _last_print(hass, CORE_ONE)
    assert state.state == "finished"
    assert state.attributes["file"] == "tangle.bgcode"
    assert state.attributes["started"] == "2026-11-30T14:02:11+00:00"
    assert state.attributes["duration"] == 2 * 3600 + 45 * 60 + 30
    history = state.attributes["history"]
    assert [job["outcome"] for job in history] == ["finished", "cancelled", "failed"]
    # A print the machine gives no name is called by its file.
    assert history[2]["file"] == "vase.bgcode"
    assert history[1]["progress"] == 37
    # A printer with no ended print has the sensor, with nothing to say yet.
    assert _last_print(hass, XL).state == STATE_UNKNOWN


async def test_settled_print_reads_history(
    hass: HomeAssistant, setup_integration: MockConfigEntry, mock_client: FakeClient
) -> None:
    newest = copy.deepcopy(mock_client.histories[CORE_ONE][0])
    newest.update(id="newest", device_id=XL, display_name="cube.bgcode", outcome="failed")
    mock_client.histories[XL] = [newest]
    mock_client.history_calls.clear()
    mock_client.queue.put_nowait(event("com.prusa.connect.device.job.settled", XL, {}))
    await flush(hass)
    assert mock_client.history_calls == [XL]
    state = _last_print(hass, XL)
    assert state.state == "failed"
    assert state.attributes["file"] == "cube.bgcode"


async def test_history_outlives_the_printer_and_the_read(
    hass: HomeAssistant, setup_integration: MockConfigEntry, mock_client: FakeClient
) -> None:
    mock_client.queue.put_nowait(
        event("com.prusa.connect.device.departed", CORE_ONE, {"device_id": CORE_ONE})
    )
    await flush(hass)
    state_id = _entity_id(hass, CORE_ONE, "state")
    assert state_id is not None
    state = hass.states.get(state_id)
    assert state is not None
    assert state.state == STATE_UNAVAILABLE
    # The record of past prints holds while the printer is away.
    assert _last_print(hass, CORE_ONE).state == "finished"
    # A history that cannot be read keeps what was read before.
    mock_client.history_error = CannotConnectError("busy")
    mock_client.queue.put_nowait(StreamConnected(reconnect=True))
    await flush(hass)
    assert _last_print(hass, CORE_ONE).state == "finished"


async def test_server_without_history(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_client: FakeClient
) -> None:
    mock_client.history_error = NotFoundError(404)
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert _entity_id(hass, CORE_ONE, "state") is not None
    assert _entity_id(hass, CORE_ONE, "last_print") is None
