"""The actions of the integration: changes no entity's own action covers."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping

import voluptuous as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN, OBJECT_CANCEL_STATES, PRUSA_STATES
from .coordinator import PrusaConnectCoordinator
from .helpers import command_error
from .library import JobObject, PrinterQueue, PrusaConnect, PrusaConnectError

SERVICE_REMOVE_FROM_QUEUE = "remove_from_queue"
SERVICE_MOVE_IN_QUEUE = "move_in_queue"
SERVICE_ANSWER_PROMPT = "answer_prompt"
SERVICE_CANCEL_OBJECT = "cancel_object"
ATTR_ENTRY = "entry"
ATTR_POSITION = "position"
ATTR_BUTTON = "button"
ATTR_OBJECT = "object"
# The queue, prompt and objects sensors' unique ids end with these keys.
QUEUE_KEY = "queue"
PROMPT_KEY = "prompt"
OBJECTS_KEY = "objects"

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
CANCEL_OBJECT_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_ENTITY_ID): cv.entity_id,
        vol.Required(ATTR_OBJECT): vol.All(cv.string, vol.Strip, vol.Length(min=1)),
    }
)

type QueueAction = Callable[[PrusaConnect, str, str], Awaitable[PrinterQueue]]


def _printer_of(
    hass: HomeAssistant, entity_id: str, key: str, wrong: str
) -> tuple[PrusaConnectCoordinator, str]:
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


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the actions."""

    async def on_queue(call: ServiceCall, action: QueueAction) -> None:
        """Run an action on one file of the queue the call's Queue sensor shows."""
        coordinator, device_id = _printer_of(hass, call.data[ATTR_ENTITY_ID], QUEUE_KEY, "not_a_queue")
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
        coordinator, device_id = _printer_of(hass, entity_id, PROMPT_KEY, "not_a_prompt")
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

    async def cancel_object(call: ServiceCall) -> None:
        """Have the printer skip one object of its print, named by id or by name."""
        entity_id = call.data[ATTR_ENTITY_ID]
        coordinator, device_id = _printer_of(hass, entity_id, OBJECTS_KEY, "not_objects")
        found = _object_to_cancel(coordinator, device_id, entity_id, call.data[ATTR_OBJECT])
        try:
            await coordinator.client.cancel_object(device_id, found.id)
        except PrusaConnectError as err:
            raise command_error(err) from err

    hass.services.async_register(
        DOMAIN, SERVICE_REMOVE_FROM_QUEUE, remove_from_queue, schema=REMOVE_FROM_QUEUE_SCHEMA
    )
    hass.services.async_register(DOMAIN, SERVICE_ANSWER_PROMPT, answer_prompt, schema=ANSWER_PROMPT_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_CANCEL_OBJECT, cancel_object, schema=CANCEL_OBJECT_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_MOVE_IN_QUEUE, move_in_queue, schema=MOVE_IN_QUEUE_SCHEMA)


def _object_to_cancel(
    coordinator: PrusaConnectCoordinator, device_id: str, entity_id: str, wanted: str
) -> JobObject:
    """The object of the printer's print that a call names, if the printer can skip it now."""
    device = coordinator.data.devices.get(device_id)
    objects = device.job_objects if device else None
    if device is None or not objects:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="no_objects",
            translation_placeholders={"entity_id": entity_id},
        )
    state = (device.printer_state or "").lower()
    if state in PRUSA_STATES and state not in OBJECT_CANCEL_STATES:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="not_printing")
    found = _find_object(wanted, objects, coordinator.object_names(device))
    if found is None:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="not_an_object",
            translation_placeholders={"object": wanted},
        )
    if isinstance(found, list):
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="ambiguous_object",
            translation_placeholders={"object": wanted, "ids": ", ".join(str(o.id) for o in found)},
        )
    if found.cancelled:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="object_cancelled",
            translation_placeholders={"object": wanted},
        )
    return found


def _find_object(
    wanted: str, objects: tuple[JobObject, ...], names: Mapping[int, str]
) -> JobObject | list[JobObject] | None:
    """The object named by its id or, ignoring case, by its name.

    An id wins over a name. A name the slicer gave more than one object answers
    every one of them, because the names are not unique.
    """
    if wanted.isdigit():
        by_id = next((o for o in objects if o.id == int(wanted)), None)
        if by_id is not None:
            return by_id
    folded = wanted.casefold()
    matches = [o for o in objects if (o.name or names.get(o.id) or "").casefold() == folded]
    if len(matches) > 1:
        return matches
    return matches[0] if matches else None
