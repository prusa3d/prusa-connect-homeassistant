"""The actions of the integration: changes no entity's own action covers."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import voluptuous as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN
from .coordinator import PrusaConnectCoordinator
from .helpers import command_error
from .library import PrinterQueue, PrusaConnect, PrusaConnectError

SERVICE_REMOVE_FROM_QUEUE = "remove_from_queue"
SERVICE_MOVE_IN_QUEUE = "move_in_queue"
SERVICE_ANSWER_PROMPT = "answer_prompt"
ATTR_ENTRY = "entry"
ATTR_POSITION = "position"
ATTR_BUTTON = "button"
# The queue and prompt sensors' unique ids end with these keys.
QUEUE_KEY = "queue"
PROMPT_KEY = "prompt"

REMOVE_FROM_QUEUE_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_ENTITY_ID): cv.entity_id,
        vol.Required(ATTR_ENTRY): cv.string,
    }
)
MOVE_IN_QUEUE_SCHEMA = REMOVE_FROM_QUEUE_SCHEMA.extend(
    {vol.Required(ATTR_POSITION): vol.All(vol.Coerce(int), vol.Range(min=0))}
)
ANSWER_PROMPT_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_ENTITY_ID): cv.entity_id,
        vol.Required(ATTR_BUTTON): cv.string,
    }
)

type QueueAction = Callable[[PrusaConnect, str, str], Awaitable[PrinterQueue]]


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the actions."""

    def printer_of(entity_id: str, key: str, wrong: str) -> tuple[PrusaConnectCoordinator, str]:
        """The coordinator and printer of one of the integration's sensors, by its key."""
        entity = er.async_get(hass).async_get(entity_id)
        if entity is None or entity.platform != DOMAIN or not entity.unique_id.endswith(f":{key}"):
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key=wrong,
                translation_placeholders={"entity_id": entity_id},
            )
        entry = hass.config_entries.async_get_entry(entity.config_entry_id or "")
        if entry is None or entry.state is not ConfigEntryState.LOADED:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="not_loaded")
        coordinator: PrusaConnectCoordinator = entry.runtime_data
        device_id = entity.unique_id.removeprefix(f"{coordinator.instance_id}:").removesuffix(f":{key}")
        return coordinator, device_id

    async def on_queue(call: ServiceCall, action: QueueAction) -> None:
        """Run an action on one file of the queue the call's Queue sensor shows."""
        coordinator, device_id = printer_of(call.data[ATTR_ENTITY_ID], QUEUE_KEY, "not_a_queue")
        file = call.data[ATTR_ENTRY]
        try:
            await coordinator.async_queue_action(lambda client: action(client, device_id, file))
        except PrusaConnectError as err:
            raise command_error(err) from err

    async def remove_from_queue(call: ServiceCall) -> None:
        await on_queue(call, lambda client, device_id, file: client.queue_remove(device_id, file))

    async def move_in_queue(call: ServiceCall) -> None:
        position = call.data[ATTR_POSITION]
        await on_queue(call, lambda client, device_id, file: client.queue_move(device_id, file, position))

    async def answer_prompt(call: ServiceCall) -> None:
        """Press a button of the prompt the call's Prompt sensor shows."""
        entity_id = call.data[ATTR_ENTITY_ID]
        coordinator, device_id = printer_of(entity_id, PROMPT_KEY, "not_a_prompt")
        device = coordinator.data.devices.get(device_id)
        dialog = device.dialog if device else None
        if dialog is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="no_prompt",
                translation_placeholders={"entity_id": entity_id},
            )
        # A button is named as the firmware names it or as the screen labels it.
        wanted = call.data[ATTR_BUTTON].strip().casefold()
        names = dict(zip(dialog.buttons, dialog.labels or dialog.buttons, strict=False))
        button = next((b for b, label in names.items() if wanted in (b.casefold(), label.casefold())), None)
        if button is None and dialog.buttons:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="not_a_button",
                translation_placeholders={
                    "button": call.data[ATTR_BUTTON].strip(),
                    "buttons": ", ".join(names.values()),
                },
            )
        # A prompt whose buttons the printer didn't name takes the label as given.
        try:
            await coordinator.client.answer_dialog(
                device_id, dialog.id, button or call.data[ATTR_BUTTON].strip()
            )
        except PrusaConnectError as err:
            raise command_error(err) from err

    hass.services.async_register(
        DOMAIN, SERVICE_REMOVE_FROM_QUEUE, remove_from_queue, schema=REMOVE_FROM_QUEUE_SCHEMA
    )
    hass.services.async_register(DOMAIN, SERVICE_ANSWER_PROMPT, answer_prompt, schema=ANSWER_PROMPT_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_MOVE_IN_QUEUE, move_in_queue, schema=MOVE_IN_QUEUE_SCHEMA)
