"""The printer's prompt: the Prompt sensor, and the action that answers it."""

from __future__ import annotations

import pytest
from homeassistant.const import ATTR_ENTITY_ID, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.prusa_connect.const import DOMAIN
from custom_components.prusa_connect.library import CommandRefusedError

from .conftest import CORE_ONE, INSTANCE, KLIPPER, MK4S_MMU, FakeClient
from .helpers import flush, telemetry


def _entity_id(hass: HomeAssistant, device_id: str, key: str = "prompt") -> str | None:
    return er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{INSTANCE}:{device_id}:{key}")


async def _answer(hass: HomeAssistant, entity_id: str | None, button: str) -> None:
    await hass.services.async_call(
        DOMAIN, "answer_prompt", {ATTR_ENTITY_ID: entity_id, "button": button}, blocking=True
    )


async def test_prompt_sensor(
    hass: HomeAssistant, setup_integration: MockConfigEntry, mock_client: FakeClient
) -> None:
    entity_id = _entity_id(hass, MK4S_MMU)
    assert entity_id is not None
    state = hass.states.get(entity_id)
    assert state is not None
    assert state.state == "Filament runout"
    assert state.attributes["text"] == "Load filament and continue."
    assert state.attributes["code"] == "10101"
    assert state.attributes["buttons"] == ["Continue", "Cancel"]
    assert state.attributes["labels"] == ["Continue", "Cancel"]
    assert state.attributes["dialog_id"] == 1
    # A printer with nothing on its screen has the sensor too, with no prompt.
    core = hass.states.get(_entity_id(hass, CORE_ONE) or "")
    assert core is not None
    assert core.state == STATE_UNKNOWN
    # A printer that can't answer prompts gets none.
    assert _entity_id(hass, KLIPPER) is None

    mock_client.queue.put_nowait(telemetry(MK4S_MMU, "/dialog/id", None))
    await flush(hass)
    state = hass.states.get(entity_id)
    assert state is not None
    assert state.state == STATE_UNKNOWN
    assert "buttons" not in state.attributes


async def test_answer_prompt(
    hass: HomeAssistant, setup_integration: MockConfigEntry, mock_client: FakeClient
) -> None:
    prompt = _entity_id(hass, MK4S_MMU)
    # The label is matched whatever its case, and sent as the printer wrote it.
    await _answer(hass, prompt, "continue")
    assert mock_client.commands[-1] == (
        MK4S_MMU,
        "core.command.dialog_action",
        {"dialog_id": 1, "button": "Continue"},
    )

    with pytest.raises(ServiceValidationError) as raised:
        await _answer(hass, prompt, "Retry")
    assert raised.value.translation_key == "not_a_button"
    assert raised.value.translation_placeholders == {"button": "Retry", "buttons": "Continue, Cancel"}

    with pytest.raises(ServiceValidationError) as raised:
        await _answer(hass, _entity_id(hass, CORE_ONE), "Continue")
    assert raised.value.translation_key == "no_prompt"

    with pytest.raises(ServiceValidationError) as raised:
        await _answer(hass, _entity_id(hass, MK4S_MMU, "state"), "Continue")
    assert raised.value.translation_key == "not_a_prompt"

    # A printer that sends only a code: its words and its button's label are the screen's.
    for path, value in (
        ("/dialog/id", 9),
        ("/dialog/code", "36832"),
        ("/dialog/buttons", ["Ignore", "Postpone5Days"]),
    ):
        mock_client.queue.put_nowait(telemetry(CORE_ONE, path, value))
    await flush(hass)
    core = hass.states.get(_entity_id(hass, CORE_ONE) or "")
    assert core is not None
    assert core.state == "HEPA Filter Expired"
    assert core.attributes["labels"] == ["Ignore", "Postpone"]
    await _answer(hass, _entity_id(hass, CORE_ONE), "Postpone")
    assert mock_client.commands[-1] == (
        CORE_ONE,
        "core.command.dialog_action",
        {"dialog_id": 9, "button": "Postpone5Days"},
    )

    mock_client.command_error = CommandRefusedError("core.command.dialog_action", machine_reason="busy")
    with pytest.raises(HomeAssistantError) as refused:
        await _answer(hass, prompt, "Cancel")
    assert refused.value.translation_key == "command_refused"
