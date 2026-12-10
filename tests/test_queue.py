"""The print queue: the Queue sensor, its buttons and the action that removes a file."""

from __future__ import annotations

import copy
from datetime import timedelta

import pytest
from homeassistant.components.button import DOMAIN as BUTTON_DOMAIN
from homeassistant.components.button import SERVICE_PRESS
from homeassistant.const import ATTR_ENTITY_ID, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.prusa_connect.const import DOMAIN
from custom_components.prusa_connect.library import ApiError, CommandRefusedError, NotFoundError

from .conftest import CORE_ONE, INSTANCE, KLIPPER, XL, FakeClient

# A file that waits on the Core One's queue in the fixture.
WAITING = "0193b0aa-0000-7000-8000-000000000002"


def _entity_id(hass: HomeAssistant, platform: str, device_id: str, key: str) -> str | None:
    return er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"{INSTANCE}:{device_id}:{key}")


def _state(hass: HomeAssistant, platform: str, device_id: str, key: str) -> State:
    entity_id = _entity_id(hass, platform, device_id, key)
    assert entity_id is not None, f"{platform} {key} of {device_id} is missing"
    state = hass.states.get(entity_id)
    assert state is not None
    return state


async def _poll(hass: HomeAssistant) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=31))
    await hass.async_block_till_done()


def _wait_on_xl(client: FakeClient) -> None:
    waiting = copy.deepcopy(client.queues_data[CORE_ONE]["entries"][1])
    client.queues_data[XL]["entries"] = [waiting]


async def test_queue_sensor(hass: HomeAssistant, setup_integration: MockConfigEntry) -> None:
    state = _state(hass, "sensor", CORE_ONE, "queue")
    assert state.state == "2"
    assert state.attributes["next"] == "bracket_0.4n_PETG.bgcode"
    assert state.attributes["printing"] == "tangle.bgcode"
    assert state.attributes["ready"] is False
    entries = state.attributes["entries"]
    assert [e["state"] for e in entries] == ["printing", "waiting", "waiting"]
    assert entries[1]["id"] == WAITING
    assert entries[1]["added"] == "2026-12-03T10:05:00+00:00"
    assert entries[2]["note"] == "send_failed"
    assert _state(hass, "sensor", XL, "queue").state == "0"
    # The extension keeps no queue for this printer.
    assert _entity_id(hass, "sensor", KLIPPER, "queue") is None


async def test_queues_are_polled(
    hass: HomeAssistant, setup_integration: MockConfigEntry, mock_client: FakeClient
) -> None:
    reads = mock_client.queue_reads
    _wait_on_xl(mock_client)
    await _poll(hass)
    assert mock_client.queue_reads == reads + 1
    assert _state(hass, "sensor", XL, "queue").state == "1"


async def test_queue_buttons(
    hass: HomeAssistant, setup_integration: MockConfigEntry, mock_client: FakeClient
) -> None:
    # The Core One prints a file from its queue, so the next one waits for it.
    assert _state(hass, "button", CORE_ONE, "queue_start").state == STATE_UNAVAILABLE
    # Nothing waits on the XL.
    assert _state(hass, "button", XL, "queue_start").state == STATE_UNAVAILABLE
    _wait_on_xl(mock_client)
    await _poll(hass)
    for key in ("queue_start", "queue_ready"):
        await hass.services.async_call(
            BUTTON_DOMAIN, SERVICE_PRESS, {ATTR_ENTITY_ID: _entity_id(hass, "button", XL, key)}, blocking=True
        )
    assert mock_client.queue_calls == [("start", XL), ("ready", XL, True)]
    # A printer marked ready has nothing left for the button to do.
    assert _state(hass, "button", XL, "queue_ready").state == STATE_UNAVAILABLE


async def test_queue_button_says_why_the_printer_refused(
    hass: HomeAssistant, setup_integration: MockConfigEntry, mock_client: FakeClient
) -> None:
    _wait_on_xl(mock_client)
    await _poll(hass)
    mock_client.queue_action_error = CommandRefusedError(
        "simple-queue/SEND_FAILED", machine_reason="Can't print now"
    )
    with pytest.raises(HomeAssistantError) as raised:
        await hass.services.async_call(
            BUTTON_DOMAIN,
            SERVICE_PRESS,
            {ATTR_ENTITY_ID: _entity_id(hass, "button", XL, "queue_start")},
            blocking=True,
        )
    assert raised.value.translation_key == "command_refused"
    assert raised.value.translation_placeholders == {"reason": "Can't print now"}


async def test_queue_buttons_wait_for_a_free_printer(
    hass: HomeAssistant, setup_integration: MockConfigEntry, mock_client: FakeClient
) -> None:
    # The XL prints a file that didn't come from its queue: the queue holds
    # nothing active, but the printer isn't free.
    _wait_on_xl(mock_client)
    mock_client.queues_data[XL]["printer"].update(free=False, state="PRINTING")
    await _poll(hass)
    for key in ("queue_start", "queue_ready"):
        assert _state(hass, "button", XL, key).state == STATE_UNAVAILABLE
    mock_client.queues_data[XL]["printer"].update(free=True, state="FINISHED")
    await _poll(hass)
    for key in ("queue_start", "queue_ready"):
        assert _state(hass, "button", XL, key).state != STATE_UNAVAILABLE


async def test_remove_from_queue(
    hass: HomeAssistant, setup_integration: MockConfigEntry, mock_client: FakeClient
) -> None:
    queue = _entity_id(hass, "sensor", CORE_ONE, "queue")
    await hass.services.async_call(
        DOMAIN, "remove_from_queue", {ATTR_ENTITY_ID: queue, "entry": WAITING}, blocking=True
    )
    assert mock_client.queue_calls == [("remove", CORE_ONE, WAITING)]
    assert _state(hass, "sensor", CORE_ONE, "queue").state == "1"

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            "remove_from_queue",
            {ATTR_ENTITY_ID: _entity_id(hass, "sensor", CORE_ONE, "state"), "entry": WAITING},
            blocking=True,
        )

    mock_client.queue_action_error = ApiError(409, code="simple-queue/ENTRY_NOT_FOUND")
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            DOMAIN, "remove_from_queue", {ATTR_ENTITY_ID: queue, "entry": WAITING}, blocking=True
        )


async def test_move_in_queue(
    hass: HomeAssistant, setup_integration: MockConfigEntry, mock_client: FakeClient
) -> None:
    queue = _entity_id(hass, "sensor", CORE_ONE, "queue")
    await hass.services.async_call(
        DOMAIN, "move_in_queue", {ATTR_ENTITY_ID: queue, "entry": WAITING, "position": 1}, blocking=True
    )
    assert mock_client.queue_calls == [("move", CORE_ONE, WAITING, "1")]
    state = _state(hass, "sensor", CORE_ONE, "queue")
    assert state.attributes["next"] == "clip.bgcode"
    assert [e["id"] for e in state.attributes["entries"]][2] == WAITING


async def test_server_without_the_queue(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_client: FakeClient
) -> None:
    mock_client.queue_error = NotFoundError(404)
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert _entity_id(hass, "sensor", CORE_ONE, "queue") is None
    assert _entity_id(hass, "button", CORE_ONE, "queue_start") is None
    # A server without the extension is not asked every 30 seconds.
    reads = mock_client.queue_reads
    await _poll(hass)
    assert mock_client.queue_reads == reads
