"""The actions of the integration: changes no entity's own action covers."""

from __future__ import annotations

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
from .library import PrusaConnectError

SERVICE_REMOVE_FROM_QUEUE = "remove_from_queue"
ATTR_ENTRY = "entry"
# The queue sensor's unique id ends with this key.
QUEUE_KEY = "queue"

REMOVE_FROM_QUEUE_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_ENTITY_ID): cv.entity_id,
        vol.Required(ATTR_ENTRY): cv.string,
    }
)


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the actions."""

    async def remove_from_queue(call: ServiceCall) -> None:
        entity_id = call.data[ATTR_ENTITY_ID]
        entity = er.async_get(hass).async_get(entity_id)
        if entity is None or entity.platform != DOMAIN or not entity.unique_id.endswith(f":{QUEUE_KEY}"):
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="not_a_queue",
                translation_placeholders={"entity_id": entity_id},
            )
        entry = hass.config_entries.async_get_entry(entity.config_entry_id or "")
        if entry is None or entry.state is not ConfigEntryState.LOADED:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="not_loaded")
        coordinator: PrusaConnectCoordinator = entry.runtime_data
        device_id = entity.unique_id.removeprefix(f"{coordinator.instance_id}:").removesuffix(f":{QUEUE_KEY}")
        file = call.data[ATTR_ENTRY]
        try:
            await coordinator.async_queue_action(lambda client: client.queue_remove(device_id, file))
        except PrusaConnectError as err:
            raise command_error(err) from err

    hass.services.async_register(
        DOMAIN, SERVICE_REMOVE_FROM_QUEUE, remove_from_queue, schema=REMOVE_FROM_QUEUE_SCHEMA
    )
