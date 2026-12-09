"""The objects of a print: the Objects sensor, their names, and the action that cancels one."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest
from homeassistant.const import ATTR_ENTITY_ID, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.prusa_connect.const import DOMAIN
from custom_components.prusa_connect.library import CannotConnectError, CommandRefusedError

from .conftest import CORE_ONE, INSTANCE, KLIPPER, MK4S_MMU, FakeClient
from .helpers import flush, telemetry

# The Core One prints tangle.bgcode in the fixture: four objects, the second skipped.
OBJECTS = [
    {"id": 0, "cancelled": False},
    {"id": 1, "cancelled": True},
    {"id": 2, "cancelled": False},
    {"id": 3, "cancelled": False},
]
# What the slicer named them in the file. Two copies share a name.
LISTING = {
    "directory": {
        "path": "usb/tangle.bgcode",
        "objects": [
            {
                "id": 0,
                "name": "Cube",
                "outline": [{"x": 10.04, "y": 20}, {"x": 30, "y": 20}, {"x": 30, "y": 40}],
            },
            {"id": 1, "name": "Gear", "outline": None},
            {"id": 2, "name": "Cube", "outline": None},
            {"id": 3, "name": "Bracket", "outline": None},
        ],
    },
    "items": [],
}


@pytest.fixture
def client() -> FakeClient:
    client = FakeClient()
    client.record(CORE_ONE)["state"]["/job/objects"] = OBJECTS
    client.files_data[(CORE_ONE, "usb/tangle.bgcode")] = LISTING
    return client


def _entity_id(hass: HomeAssistant, device_id: str, key: str = "objects") -> str | None:
    return er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{INSTANCE}:{device_id}:{key}")


def _state(hass: HomeAssistant, device_id: str = CORE_ONE) -> State:
    state = hass.states.get(_entity_id(hass, device_id) or "")
    assert state is not None
    return state


async def _settle(hass: HomeAssistant) -> None:
    """Let the throttled write fire and the name reads it starts finish."""
    await flush(hass)
    await hass.async_block_till_done()


async def _cancel(hass: HomeAssistant, entity_id: str | None, wanted: Any) -> None:
    await hass.services.async_call(
        DOMAIN, "cancel_object", {ATTR_ENTITY_ID: entity_id, "object": wanted}, blocking=True
    )


async def test_objects_sensor(
    hass: HomeAssistant, setup_integration: MockConfigEntry, mock_client: FakeClient
) -> None:
    await _settle(hass)
    state = _state(hass)
    assert state.state == "4"
    assert state.attributes["cancelled"] == 1
    # The printer sends no names: they are the slicer's, from the file.
    # So are the outlines, for the objects the file outlines.
    assert state.attributes["objects"] == [
        {"id": 0, "name": "Cube", "cancelled": False, "outline": [[10.0, 20.0], [30.0, 20.0], [30.0, 40.0]]},
        {"id": 1, "name": "Gear", "cancelled": True, "outline": None},
        {"id": 2, "name": "Cube", "cancelled": False, "outline": None},
        {"id": 3, "name": "Bracket", "cancelled": False, "outline": None},
    ]
    # The printer reads the file again, once for the print.
    assert mock_client.file_calls == [(CORE_ONE, "/usb/tangle.bgcode", True)]
    # A printer that can cancel objects and reports none has the sensor, unknown.
    assert _state(hass, MK4S_MMU).state == STATE_UNKNOWN
    # One that can't, and reports none, gets no sensor.
    assert _entity_id(hass, KLIPPER) is None

    # A new set for the same print keeps the names and reads nothing again.
    mock_client.queue.put_nowait(
        telemetry(CORE_ONE, "/job/objects", [{**o, "cancelled": True} for o in OBJECTS])
    )
    await _settle(hass)
    state = _state(hass)
    assert state.attributes["cancelled"] == 4
    assert state.attributes["objects"][0]["name"] == "Cube"
    assert len(mock_client.file_calls) == 1

    # A new print drops the names until its own file answers.
    mock_client.files_data[(CORE_ONE, "usb/tangle.bgcode")] = {"directory": {}, "items": []}
    mock_client.queue.put_nowait(telemetry(CORE_ONE, "/job/id", 4))
    mock_client.queue.put_nowait(telemetry(CORE_ONE, "/job/objects", [{"id": 0, "cancelled": False}]))
    await _settle(hass)
    state = _state(hass)
    assert state.state == "1"
    assert state.attributes["objects"] == [{"id": 0, "name": None, "cancelled": False, "outline": None}]
    assert len(mock_client.file_calls) == 2

    # The printer forgets the set when it starts a print it says nothing about.
    mock_client.queue.put_nowait(telemetry(CORE_ONE, "/job/objects", None))
    await _settle(hass)
    # The print record of the fixture carries no objects either.
    assert _state(hass).state == STATE_UNKNOWN


async def test_names_wait_for_the_printer(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_client: FakeClient
) -> None:
    """An answer the printer is still reading is asked for again until it lands."""
    mock_client.files_reading = 2
    with patch("custom_components.prusa_connect.coordinator.OBJECT_NAMES_WAIT", 0):
        config_entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(config_entry.entry_id)
        await hass.async_block_till_done()
    assert mock_client.file_calls == [
        (CORE_ONE, "/usb/tangle.bgcode", True),
        (CORE_ONE, "/usb/tangle.bgcode", False),
        (CORE_ONE, "/usb/tangle.bgcode", False),
    ]
    assert _state(hass).attributes["objects"][1]["name"] == "Gear"


async def test_names_that_fail_wait_for_a_refresh(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_client: FakeClient
) -> None:
    mock_client.files_error = CannotConnectError("gone")
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    state = _state(hass)
    # The objects show without names, and the read is not tried on every change.
    assert state.state == "4"
    assert state.attributes["objects"][0]["name"] is None
    mock_client.queue.put_nowait(telemetry(CORE_ONE, "/job/progress", 50))
    await _settle(hass)
    assert len(mock_client.file_calls) == 1

    # A full refresh tries again.
    mock_client.files_error = None
    coordinator = config_entry.runtime_data
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert len(mock_client.file_calls) == 2
    assert _state(hass).attributes["objects"][0]["name"] == "Cube"


async def test_cancel_object(
    hass: HomeAssistant, setup_integration: MockConfigEntry, mock_client: FakeClient
) -> None:
    await _settle(hass)
    objects = _entity_id(hass, CORE_ONE)

    # By id, as the objects attribute lists it, sent as the printer's own number.
    await _cancel(hass, objects, 2)
    assert mock_client.commands[-1] == (CORE_ONE, "core.command.cancel_object", {"id": 2})
    # By a name only one object has, whatever its case and the spaces around it.
    await _cancel(hass, objects, " bracket ")
    assert mock_client.commands[-1] == (CORE_ONE, "core.command.cancel_object", {"id": 3})

    with pytest.raises(ServiceValidationError) as raised:
        await _cancel(hass, objects, "Gear")
    assert raised.value.translation_key == "object_cancelled"

    with pytest.raises(ServiceValidationError) as raised:
        await _cancel(hass, objects, "Cube")
    assert raised.value.translation_key == "ambiguous_object"
    assert raised.value.translation_placeholders == {"object": "Cube", "ids": "0, 2"}

    with pytest.raises(ServiceValidationError) as raised:
        await _cancel(hass, objects, "7")
    assert raised.value.translation_key == "not_an_object"

    with pytest.raises(ServiceValidationError) as raised:
        await _cancel(hass, _entity_id(hass, CORE_ONE, "state"), 0)
    assert raised.value.translation_key == "not_objects"

    with pytest.raises(ServiceValidationError) as raised:
        await _cancel(hass, _entity_id(hass, MK4S_MMU), 0)
    assert raised.value.translation_key == "no_objects"

    mock_client.command_error = CommandRefusedError("core.command.cancel_object", None, "Can't do that now")
    with pytest.raises(HomeAssistantError) as refused:
        await _cancel(hass, objects, 0)
    assert refused.value.translation_key == "command_refused"
    mock_client.command_error = None

    # A printer that has stopped printing skips nothing.
    mock_client.queue.put_nowait(telemetry(CORE_ONE, "/state", "FINISHED"))
    await _settle(hass)
    with pytest.raises(ServiceValidationError) as raised:
        await _cancel(hass, objects, 0)
    assert raised.value.translation_key == "not_printing"
