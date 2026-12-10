"""Push coordinator: a REST snapshot kept current by the event stream."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    CONF_INSTANCE_ID,
    CONF_UPDATE_THROTTLE,
    DEFAULT_UPDATE_THROTTLE,
    DEVICE_REFETCH_DELAY,
    DOMAIN,
    FALLBACK_REFRESH,
    HISTORY_LENGTH,
    OBJECT_NAMES_TRIES,
    OBJECT_NAMES_WAIT,
    QUEUE_REFRESH,
    STREAM_RESTART_DELAY,
)
from .library import (
    EVENT_ARRIVED,
    EVENT_CONTINUITY_LOST,
    EVENT_DEPARTED,
    EVENT_JOB_SETTLED,
    EVENT_JOB_STARTED,
    EVENT_PRESENCE,
    EVENT_RECORD,
    EVENT_TELEMETRY,
    AuthenticationError,
    Camera,
    Device,
    DeviceJob,
    DeviceStates,
    Event,
    ForbiddenError,
    NotFoundError,
    PrinterQueue,
    PrusaConnect,
    PrusaConnectError,
    StreamConnected,
    StreamDisconnected,
)

_LOGGER = logging.getLogger(__name__)

type PrusaConnectConfigEntry = ConfigEntry[PrusaConnectCoordinator]

# Events after which the device record is read again rather than patched:
# they change members that telemetry does not carry, such as the job's name.
_REFETCH_EVENTS = frozenset({EVENT_ARRIVED, EVENT_RECORD, EVENT_JOB_STARTED, EVENT_JOB_SETTLED})


def print_key(device: Device) -> str | None:
    """What tells one print of a printer from the next: the job number and the file."""
    path = device.job_path
    if path is None:
        return None
    return f"{device.job_id or ''}:{path}"


@dataclass(frozen=True)
class ObjectLabels:
    """What a print's file says of its objects, by object id, for one print.

    ``names`` are the slicer's labels, and ``outlines`` each object's outline on
    the bed as ``(x, y)`` points in millimetres from the bed's origin.
    """

    print_key: str
    names: Mapping[int, str]
    outlines: Mapping[int, tuple[tuple[float, float], ...]]


@dataclass
class FleetData:
    """What the coordinator holds: every device and camera the token sees.

    ``history`` holds the ended prints of each printer whose history the server
    answered, newest first. A printer is missing from it when the server keeps
    no history it may read. ``queues`` holds each printer's print queue, and is
    empty on a server without the simple-queue extension. ``object_labels``
    holds the names and outlines the file of each printer's print gives its
    objects, read from the printer, because Prusa firmware reports the objects
    without them.
    """

    devices: dict[str, Device] = field(default_factory=dict)
    cameras: dict[str, Camera] = field(default_factory=dict)
    history: dict[str, list[DeviceJob]] = field(default_factory=dict)
    queues: dict[str, PrinterQueue] = field(default_factory=dict)
    object_labels: dict[str, ObjectLabels] = field(default_factory=dict)


class PrusaConnectCoordinator(DataUpdateCoordinator[FleetData]):
    """Holds the fleet, refreshed over REST and patched from the event stream."""

    config_entry: PrusaConnectConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: PrusaConnectConfigEntry,
        client: PrusaConnect,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=FALLBACK_REFRESH,
            always_update=True,
        )
        self.client = client
        self.instance_id: str = entry.data[CONF_INSTANCE_ID]
        self.server_version: str | None = None
        self.vocabulary = DeviceStates()
        self.stream_connected = False
        self._throttle = float(entry.options.get(CONF_UPDATE_THROTTLE, DEFAULT_UPDATE_THROTTLE))
        self._push_unsub: CALLBACK_TYPE | None = None
        self._refetch_unsub: CALLBACK_TYPE | None = None
        self._refetch_ids: set[str] = set()
        # Printers whose print just ended, so whose history is read again.
        self._history_ids: set[str] = set()
        # A print started or ended, so the queues are read again.
        self._queues_wanted = False
        # Whether the server answered the queues: only then are they polled.
        self._queues_served = False
        self._full_refresh_wanted = False
        self._restart_unsub: CALLBACK_TYPE | None = None
        # Devices the stream mentions that the listing does not carry, such
        # as a device of another kind. They are not fetched again and again.
        self._ignored_ids: set[str] = set()
        # Printers whose object names are being read, and the prints whose
        # names could not be read: those wait for the next full refresh.
        self._names_reading: set[str] = set()
        self._names_failed: set[tuple[str, str]] = set()

    async def _async_setup(self) -> None:
        """Read what does not change while the server runs."""
        try:
            self.server_version = (await self.client.health()).version
            self.vocabulary = await self.client.device_states()
        except AuthenticationError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except ForbiddenError:
            # A token without access to the vocabulary still reads devices.
            self.vocabulary = DeviceStates()
        except PrusaConnectError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="cannot_connect",
                translation_placeholders={"error": str(err)},
            ) from err

    async def _async_update_data(self) -> FleetData:
        try:
            devices = await self.client.devices()
            cameras = await self.client.cameras()
            printers = [d.id for d in devices if d.kind == "printer"]
            history = await self._async_read_history(printers)
            queues = await self._async_read_queues()
        except AuthenticationError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except PrusaConnectError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="cannot_connect",
                translation_placeholders={"error": str(err)},
            ) from err
        data = FleetData(
            devices={d.id: d for d in devices if d.kind == "printer"},
            cameras={c.name: c for c in cameras},
            history=history,
            queues=queues,
            # Labels are read once for each print, and a refresh keeps them.
            object_labels=dict(self.data.object_labels) if self.data else {},
        )
        self._names_failed.clear()
        self._sync_device_registry(data)
        return data

    async def _async_read_history(self, device_ids: Iterable[str]) -> dict[str, list[DeviceJob]]:
        """Read the ended prints of these printers.

        A history that cannot be read now keeps what was read before: it is a
        record of past prints, so an older copy is still true. A server that
        keeps no history, or none this token may read, leaves the printer out.

        The printers are read one after another: each is one short request, and
        a refresh that runs as one task finishes before the stream reads on.
        """
        previous = self.data.history if self.data else {}
        history: dict[str, list[DeviceJob]] = {}
        for device_id in device_ids:
            try:
                history[device_id] = await self.client.job_history(device_id, HISTORY_LENGTH)
            except AuthenticationError:
                raise
            except PrusaConnectError as err:
                _LOGGER.debug("Reading the print history of %s failed: %s", device_id, err)
                if device_id in previous:
                    history[device_id] = previous[device_id]
        return history

    # -- print queue -----------------------------------------------------

    async def _async_read_queues(self) -> dict[str, PrinterQueue]:
        """Read every printer's queue from the simple-queue extension.

        A server without the extension, or one whose queues this token may not
        read, has none. A read that fails otherwise keeps the queues read before.
        """
        try:
            queues = await self.client.queues()
        except AuthenticationError:
            raise
        except (NotFoundError, ForbiddenError):
            self._queues_served = False
            return {}
        except PrusaConnectError as err:
            _LOGGER.debug("Reading the print queues failed: %s", err)
            return self.data.queues if self.data else {}
        self._queues_served = True
        return queues

    @callback
    def async_start_queue_polling(self) -> None:
        """Read the queues every QUEUE_REFRESH while the entry is loaded."""
        self.config_entry.async_on_unload(
            async_track_time_interval(self.hass, self._async_poll_queues, QUEUE_REFRESH)
        )

    async def _async_poll_queues(self, _now: datetime | None = None) -> None:
        # A server without the extension is asked again only by a full refresh.
        if not self.last_update_success or not self._queues_served:
            return
        try:
            queues = await self._async_read_queues()
        except AuthenticationError:
            self.config_entry.async_start_reauth(self.hass)
            return
        if queues != self.data.queues:
            self.data.queues = queues
            self.async_set_updated_data(self.data)

    async def async_queue_action(self, action: Callable[[PrusaConnect], Awaitable[PrinterQueue]]) -> None:
        """Run an action on a printer's queue and show the queue it answers with."""
        queue = await action(self.client)
        self.data.queues[queue.device_id] = queue
        self.async_set_updated_data(self.data)

    # -- object names ----------------------------------------------------

    def object_labels(self, device: Device) -> ObjectLabels | None:
        """The names and outlines the file of the printer's print gives its objects."""
        held = self.data.object_labels.get(device.id)
        if held is None or held.print_key != print_key(device):
            return None
        return held

    def object_names(self, device: Device) -> Mapping[int, str]:
        """The names the file of the printer's print gives its objects, by id."""
        held = self.object_labels(device)
        return held.names if held is not None else {}

    @callback
    def async_update_listeners(self) -> None:
        """Write the entities, then read the object names of any new print."""
        super().async_update_listeners()
        if self.last_update_success and self.data is not None:
            self._want_object_names()

    @callback
    def _want_object_names(self) -> None:
        """Start reading the object names of each print that has objects and no names yet.

        The names come from the file on the printer, so they are read only for a
        printer that is connected and that this token may operate, which the
        server's files route asks for.
        """
        for device in self.data.devices.values():
            key = print_key(device)
            path = device.job_path
            if (
                key is None
                or path is None
                or not device.job_objects
                or not device.connected
                or not device.may("operate")
                or device.id in self._names_reading
                or (device.id, key) in self._names_failed
            ):
                continue
            held = self.data.object_labels.get(device.id)
            if held is not None and held.print_key == key:
                continue
            self._names_reading.add(device.id)
            self.config_entry.async_create_task(
                self.hass,
                self._async_read_object_names(device.id, key, path),
                f"{DOMAIN} object names {device.id}",
                eager_start=False,
            )

    async def _async_read_object_names(self, device_id: str, key: str, path: str) -> None:
        """Have the printer read the print's file again, and keep the names it labels.

        The printer reads the file again because a file sent again under the
        same name keeps its path and can change its objects.
        """
        try:
            found = await self.client.file_objects(device_id, path, refresh=True)
            for _ in range(OBJECT_NAMES_TRIES):
                if not found.reading:
                    break
                await asyncio.sleep(OBJECT_NAMES_WAIT)
                found = await self.client.file_objects(device_id, path)
        except AuthenticationError:
            self.config_entry.async_start_reauth(self.hass)
            return
        except PrusaConnectError as err:
            _LOGGER.debug("Reading the object names of %s failed: %s", path, err)
            self._names_failed.add((device_id, key))
            return
        finally:
            self._names_reading.discard(device_id)
        if found.reading or found.failed:
            # Still reading, or the read failed: the names may be an older file's.
            _LOGGER.debug("The printer did not read the object names of %s", path)
            self._names_failed.add((device_id, key))
            return
        self.data.object_labels[device_id] = ObjectLabels(key, dict(found.names), dict(found.outlines))
        self.async_set_updated_data(self.data)

    # -- device registry -------------------------------------------------

    def device_identifier(self, device_id: str) -> tuple[str, str]:
        return (DOMAIN, f"{self.instance_id}:{device_id}")

    @property
    def hub_identifier(self) -> tuple[str, str]:
        return (DOMAIN, self.instance_id)

    def _sync_device_registry(self, data: FleetData) -> None:
        """Keep firmware versions current and drop printers that are gone."""
        registry = dr.async_get(self.hass)
        known = {self.device_identifier(device_id): d for device_id, d in data.devices.items()}
        for entry in dr.async_entries_for_config_entry(registry, self.config_entry.entry_id):
            identifier = next((i for i in entry.identifiers if i[0] == DOMAIN), None)
            if identifier is None or identifier == self.hub_identifier:
                continue
            device = known.get(identifier)
            if device is None:
                registry.async_update_device(entry.id, remove_config_entry_id=self.config_entry.entry_id)
            elif entry.sw_version != device.firmware or entry.name != device.name:
                registry.async_update_device(entry.id, sw_version=device.firmware, name=device.name)

    # -- event stream ----------------------------------------------------

    @callback
    def async_start_stream(self) -> None:
        """Read the event stream for as long as the entry is loaded."""
        self.config_entry.async_create_background_task(
            self.hass, self._async_run_stream(), f"{DOMAIN} event stream"
        )

    async def _async_run_stream(self) -> None:
        try:
            async for item in self.client.events():
                if isinstance(item, Event):
                    self._handle_event(item)
                elif isinstance(item, StreamConnected):
                    self.stream_connected = True
                    # Telemetry is never replayed, so whatever changed before
                    # this connection is read again.
                    await self.async_refresh()
                elif isinstance(item, StreamDisconnected):
                    self.stream_connected = False
                    self._cancel_pending()
                    _LOGGER.debug("Event stream dropped: %s", item.error)
                    # A refresh tells a dropped stream from a server that is gone,
                    # and marks the entities unavailable in the second case.
                    await self.async_refresh()
        except AuthenticationError as err:
            # The token was revoked or expired: what the entities show is no
            # longer current, so they go unavailable until it is replaced.
            self.stream_connected = False
            self._cancel_pending()
            self.async_set_update_error(err)
            self.config_entry.async_start_reauth(self.hass)
        except PrusaConnectError as err:
            self.stream_connected = False
            self._cancel_pending()
            _LOGGER.warning("The event stream stopped, retrying in %s s: %s", STREAM_RESTART_DELAY, err)
            self.async_set_update_error(err)
            self._restart_unsub = async_call_later(self.hass, STREAM_RESTART_DELAY, self._restart_stream)

    @callback
    def _restart_stream(self, _now: object) -> None:
        self._restart_unsub = None
        self.async_start_stream()

    @callback
    def _handle_event(self, event: Event) -> None:
        if event.type == EVENT_CONTINUITY_LOST:
            self._full_refresh_wanted = True
            self._schedule_refetch()
            return
        device_id = event.device_id
        if device_id is None:
            return
        if event.type == EVENT_ARRIVED:
            self._ignored_ids.discard(device_id)
        elif device_id in self._ignored_ids:
            return
        device = self.data.devices.get(device_id)
        if event.type == EVENT_TELEMETRY:
            path = event.data.get("path")
            if device is None:
                self._refetch_ids.add(device_id)
                self._schedule_refetch()
            elif isinstance(path, str):
                device.apply(path, event.data.get("value"))
                self._schedule_push()
        elif event.type == EVENT_PRESENCE and device is not None:
            device.connected = bool(event.data.get("connected"))
            self._schedule_push()
        elif event.type == EVENT_DEPARTED and device is not None:
            device.connected = False
            self._schedule_push()
        elif event.type in _REFETCH_EVENTS:
            self._refetch_ids.add(device_id)
            if event.type == EVENT_JOB_SETTLED:
                self._history_ids.add(device_id)
            if event.type in (EVENT_JOB_STARTED, EVENT_JOB_SETTLED):
                self._queues_wanted = True
            self._schedule_refetch()

    @callback
    def _schedule_push(self) -> None:
        """Write entity states at most once per throttle window."""
        if self._push_unsub is None:
            self._push_unsub = async_call_later(self.hass, self._throttle, self._push)

    @callback
    def _push(self, _now: object) -> None:
        self._push_unsub = None
        # A write queued before the stream or the server failed must not mark
        # the data current again: only a refresh does that.
        if self.last_update_success:
            self.async_set_updated_data(self.data)

    @callback
    def _cancel_pending(self) -> None:
        """Drop queued writes and refetches; a refresh decides what is current."""
        for unsub in (self._push_unsub, self._refetch_unsub):
            if unsub is not None:
                unsub()
        self._push_unsub = self._refetch_unsub = None

    @callback
    def _schedule_refetch(self) -> None:
        if self._refetch_unsub is None:
            self._refetch_unsub = async_call_later(self.hass, DEVICE_REFETCH_DELAY, self._start_refetch)

    @callback
    def _start_refetch(self, _now: object) -> None:
        self._refetch_unsub = None
        self.config_entry.async_create_task(self.hass, self._async_refetch(), f"{DOMAIN} refetch")

    async def _async_refetch(self) -> None:
        ids, self._refetch_ids = self._refetch_ids, set()
        # A full refresh below reads every history, so these are dropped with it.
        history_ids, self._history_ids = self._history_ids, set()
        queues_wanted, self._queues_wanted = self._queues_wanted, False
        if self._full_refresh_wanted:
            self._full_refresh_wanted = False
            await self.async_refresh()
            return
        unknown = [i for i in ids if i not in self.data.devices]
        if unknown:
            # A device this coordinator has not seen: entities and registry
            # entries are created from a full refresh.
            await self.async_refresh()
            self._ignored_ids.update(i for i in unknown if i not in self.data.devices)
            return
        results = await asyncio.gather(*(self.client.device(i) for i in ids), return_exceptions=True)
        for result in results:
            if isinstance(result, AuthenticationError):
                self.config_entry.async_start_reauth(self.hass)
                return
            if isinstance(result, BaseException):
                # A device that is gone, or a server that is: a full refresh
                # drops the first and marks the entities unavailable for the
                # second.
                _LOGGER.debug("Refetching a device failed: %s", result)
                await self.async_refresh()
                return
            self.data.devices[result.id] = result
        try:
            if history_ids:
                self.data.history.update(await self._async_read_history(history_ids))
            if queues_wanted and self._queues_served:
                self.data.queues = await self._async_read_queues()
        except AuthenticationError:
            self.config_entry.async_start_reauth(self.hass)
            return
        self.async_set_updated_data(self.data)

    async def async_shutdown(self) -> None:
        for unsub in (self._push_unsub, self._refetch_unsub, self._restart_unsub):
            if unsub is not None:
                unsub()
        self._push_unsub = self._refetch_unsub = self._restart_unsub = None
        await super().async_shutdown()
