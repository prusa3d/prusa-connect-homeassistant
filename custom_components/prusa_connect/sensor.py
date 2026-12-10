"""Sensors of Prusa Connect printers and their tools."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    REVOLUTIONS_PER_MINUTE,
    EntityCategory,
    UnitOfLength,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import PRUSA_STATES
from .coordinator import PrusaConnectConfigEntry, PrusaConnectCoordinator
from .entity import (
    PrusaConnectEntity,
    PrusaConnectToolEntity,
    async_add_entities_as_found,
    enabled_heads,
    enabled_slots,
)
from .library import (
    VERB_CANCEL_OBJECT,
    VERB_DIALOG_ACTION,
    Device,
    DeviceJob,
    Dialog,
    JobObject,
    PrinterQueue,
    QueueEntry,
    Tool,
)

PARALLEL_UPDATES = 0

# How a print can end, as the server records it.
JOB_OUTCOMES = ("finished", "failed", "cancelled", "unknown")


def _job_value[T](getter: Callable[[Device], T | None]) -> Callable[[Device], T | None]:
    """A job reading, or nothing while the printer carries no print."""
    return lambda device: getter(device) if device.has_job else None


def _finish_time(device: Device) -> datetime | None:
    remaining = device.job_time_remaining
    if not device.has_job or remaining is None:
        return None
    # Rounded to the minute, so the estimate does not move every second.
    finish = dt_util.utcnow() + timedelta(seconds=remaining)
    return finish.replace(second=0, microsecond=0)


@dataclass(frozen=True, kw_only=True)
class PrinterSensorDescription(SensorEntityDescription):
    value_fn: Callable[[Device], Any]
    exists_fn: Callable[[Device], bool] = lambda _: True


@dataclass(frozen=True, kw_only=True)
class ToolSensorDescription(SensorEntityDescription):
    value_fn: Callable[[Tool], Any]
    exists_fn: Callable[[Device, Tool], bool] = lambda _d, _t: True


PRINTER_SENSORS: tuple[PrinterSensorDescription, ...] = (
    PrinterSensorDescription(
        key="progress",
        translation_key="progress",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        value_fn=_job_value(lambda d: d.job_progress),
    ),
    PrinterSensorDescription(
        key="time_remaining",
        translation_key="time_remaining",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        suggested_unit_of_measurement=UnitOfTime.MINUTES,
        suggested_display_precision=0,
        value_fn=_job_value(lambda d: d.job_time_remaining),
    ),
    PrinterSensorDescription(
        key="time_printing",
        translation_key="time_printing",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        suggested_unit_of_measurement=UnitOfTime.MINUTES,
        suggested_display_precision=0,
        entity_registry_enabled_default=False,
        value_fn=_job_value(lambda d: d.job_time_printing),
    ),
    PrinterSensorDescription(
        key="finish_time",
        translation_key="finish_time",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=_finish_time,
    ),
    PrinterSensorDescription(
        key="job_name",
        translation_key="job_name",
        value_fn=_job_value(lambda d: d.job_name),
    ),
    PrinterSensorDescription(
        key="bed_temperature",
        translation_key="bed_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda d: d.bed_temp,
        exists_fn=lambda d: d.bed_temp is not None,
    ),
    *(
        PrinterSensorDescription(
            key=f"axis_{axis}",
            translation_key=f"axis_{axis}",
            device_class=SensorDeviceClass.DISTANCE,
            native_unit_of_measurement=UnitOfLength.MILLIMETERS,
            state_class=SensorStateClass.MEASUREMENT,
            suggested_display_precision=1,
            entity_category=EntityCategory.DIAGNOSTIC,
            entity_registry_enabled_default=False,
            value_fn=lambda d, axis=axis: d.axis(axis),  # type: ignore[misc]
            exists_fn=lambda d, axis=axis: d.axis(axis) is not None,  # type: ignore[misc]
        )
        for axis in ("x", "y", "z")
    ),
)


def _material(tool: Tool) -> str | None:
    # An empty abbreviation is a tool with nothing loaded.
    return tool.material or None


HEAD_SENSORS: tuple[ToolSensorDescription, ...] = (
    ToolSensorDescription(
        key="nozzle_temperature",
        translation_key="nozzle_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda t: t.nozzle_temp,
    ),
    ToolSensorDescription(
        key="material",
        translation_key="material",
        value_fn=_material,
        # A head with a feeder prints the material of the loaded slot, which
        # the slot's own sensor reports.
        exists_fn=lambda _d, t: t.feeder is None and t.material is not None,
    ),
    ToolSensorDescription(
        key="nozzle_diameter",
        translation_key="nozzle_diameter",
        device_class=SensorDeviceClass.DISTANCE,
        native_unit_of_measurement=UnitOfLength.MILLIMETERS,
        suggested_display_precision=2,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda t: t.nozzle_diameter,
        exists_fn=lambda _d, t: t.nozzle_diameter is not None,
    ),
    ToolSensorDescription(
        key="print_fan_speed",
        translation_key="print_fan_speed",
        native_unit_of_measurement=REVOLUTIONS_PER_MINUTE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda t: t.print_fan_rpm,
        exists_fn=lambda _d, t: t.print_fan_rpm is not None,
    ),
    ToolSensorDescription(
        key="heatbreak_fan_speed",
        translation_key="heatbreak_fan_speed",
        native_unit_of_measurement=REVOLUTIONS_PER_MINUTE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda t: t.heatbreak_fan_rpm,
        exists_fn=lambda _d, t: t.heatbreak_fan_rpm is not None,
    ),
    ToolSensorDescription(
        key="feeder_progress",
        translation_key="feeder_progress",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda t: t.feeder.mmu_progress_code if t.feeder else None,
        exists_fn=lambda _d, t: t.feeder is not None,
    ),
    ToolSensorDescription(
        key="feeder_command",
        translation_key="feeder_command",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda t: t.feeder.mmu_command_in_progress if t.feeder else None,
        exists_fn=lambda _d, t: t.feeder is not None,
    ),
)

SLOT_SENSORS: tuple[ToolSensorDescription, ...] = (
    ToolSensorDescription(
        key="material",
        translation_key="slot_material",
        value_fn=_material,
    ),
)


def _entities(coordinator: PrusaConnectCoordinator, device: Device) -> Iterator[Entity]:
    yield PrinterStateSensor(coordinator, device)
    if device.id in coordinator.data.history:
        yield LastPrintSensor(coordinator, device)
    if device.id in coordinator.data.queues:
        yield QueueSensor(coordinator, device)
    if device.supports(VERB_DIALOG_ACTION) or device.dialog is not None:
        yield PromptSensor(coordinator, device)
    if device.supports(VERB_CANCEL_OBJECT) or device.job_objects is not None:
        yield ObjectsSensor(coordinator, device)
    for description in PRINTER_SENSORS:
        if description.exists_fn(device):
            yield PrinterSensor(coordinator, device, description)
    for head in enabled_heads(device):
        for tool_description in HEAD_SENSORS:
            if tool_description.exists_fn(device, head):
                yield ToolSensor(coordinator, device, head, tool_description)
        for slot in enabled_slots(device, head):
            for tool_description in SLOT_SENSORS:
                if tool_description.exists_fn(device, slot):
                    yield ToolSensor(coordinator, device, slot, tool_description)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PrusaConnectConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    async_add_entities_as_found(entry, async_add_entities, _entities)


class PrinterSensor(PrusaConnectEntity, SensorEntity):
    entity_description: PrinterSensorDescription

    def __init__(
        self,
        coordinator: PrusaConnectCoordinator,
        device: Device,
        description: PrinterSensorDescription,
    ) -> None:
        super().__init__(coordinator, device, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        device = self.device
        return self.entity_description.value_fn(device) if device else None


class ToolSensor(PrusaConnectToolEntity, SensorEntity):
    entity_description: ToolSensorDescription

    def __init__(
        self,
        coordinator: PrusaConnectCoordinator,
        device: Device,
        tool: Tool,
        description: ToolSensorDescription,
    ) -> None:
        super().__init__(coordinator, device, tool, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        tool = self.tool
        return self.entity_description.value_fn(tool) if tool else None


class PrinterStateSensor(PrusaConnectEntity, SensorEntity):
    """The machine state, translated for the states Prusa printers report.

    Another vendor's driver may report states outside that set. They are kept
    as the machine spells them, lower-cased, rather than dropped.
    """

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_translation_key = "state"

    def __init__(self, coordinator: PrusaConnectCoordinator, device: Device) -> None:
        super().__init__(coordinator, device, "state")

    @property
    def native_value(self) -> str | None:
        device = self.device
        state = device.printer_state if device else None
        return state.lower() if state else None

    @property
    def options(self) -> list[str]:
        options = set(PRUSA_STATES)
        options.update(s.lower() for s in self.coordinator.vocabulary.states)
        if (current := self.native_value) is not None:
            options.add(current)
        return sorted(options)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        device = self.device
        volume = device.build_volume if device else None
        if volume is None:
            return None
        return {
            "build_volume_x": volume.x_mm,
            "build_volume_y": volume.y_mm,
            "build_volume_z": volume.z_mm,
        }


def _job_attributes(job: DeviceJob) -> dict[str, Any]:
    duration = job.duration
    return {
        "file": job.name,
        "outcome": job.outcome,
        "progress": job.progress,
        "started": job.started.isoformat() if job.started else None,
        "ended": job.ended.isoformat() if job.ended else None,
        "duration": round(duration) if duration is not None else None,
    }


class LastPrintSensor(PrusaConnectEntity, SensorEntity):
    """How the most recent print that ended went, with the prints before it.

    The ``history`` attribute lists the recent prints, newest first, and is
    left out of the recorder: the server keeps the history itself.
    """

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_translation_key = "last_print"
    _unrecorded_attributes = frozenset({"history"})

    def __init__(self, coordinator: PrusaConnectCoordinator, device: Device) -> None:
        super().__init__(coordinator, device, "last_print")
        self._attr_options = list(JOB_OUTCOMES)

    @property
    def available(self) -> bool:
        # A record of past prints holds while the printer is away.
        return self.coordinator.last_update_success and self.device is not None

    @property
    def _history(self) -> list[DeviceJob]:
        return self.coordinator.data.history.get(self.device_id, [])

    @property
    def native_value(self) -> str | None:
        history = self._history
        if not history:
            return None
        outcome = history[0].outcome
        return outcome if outcome in JOB_OUTCOMES else "unknown"

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        history = self._history
        if not history:
            return None
        return {**_job_attributes(history[0]), "history": [_job_attributes(job) for job in history]}


def _entry_attributes(entry: QueueEntry) -> dict[str, Any]:
    return {
        "id": entry.id,
        "file": entry.name,
        "state": entry.state,
        "note": entry.note,
        "added": entry.added_at.isoformat() if entry.added_at else None,
        "estimated": entry.estimated_seconds,
        "material": entry.material,
    }


class QueueSensor(PrusaConnectEntity, SensorEntity):
    """How many files wait on the printer's print queue, with the queue itself.

    The ``entries`` attribute lists the file on its way or printing first, then
    the waiting files in the order they print, and is left out of the recorder.
    """

    _attr_translation_key = "queue"
    _unrecorded_attributes = frozenset({"entries"})

    def __init__(self, coordinator: PrusaConnectCoordinator, device: Device) -> None:
        super().__init__(coordinator, device, "queue")

    @property
    def available(self) -> bool:
        # The queue is kept on the server while the printer is away.
        return self.coordinator.last_update_success and self._queue is not None

    @property
    def _queue(self) -> PrinterQueue | None:
        return self.coordinator.data.queues.get(self.device_id)

    @property
    def native_value(self) -> int | None:
        queue = self._queue
        return len(queue.waiting) if queue else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        queue = self._queue
        if queue is None:
            return None
        active, waiting = queue.active, queue.waiting
        shown = (active, *waiting) if active else waiting
        return {
            "next": waiting[0].name if waiting else None,
            "printing": active.name if active else None,
            "ready": queue.ready,
            "starts_alone": queue.starts_alone,
            "entries": [_entry_attributes(entry) for entry in shown],
        }


class PromptSensor(PrusaConnectEntity, SensorEntity):
    """The prompt the printer shows while it waits for a person, with its buttons.

    The state is the prompt's title, or its text when it has none, and unknown
    while no prompt is up. ``prusa_connect.answer_prompt`` presses one of the
    buttons the ``buttons`` attribute lists, by its name or by the label the
    ``labels`` attribute gives it.
    """

    _attr_translation_key = "prompt"

    def __init__(self, coordinator: PrusaConnectCoordinator, device: Device) -> None:
        super().__init__(coordinator, device, "prompt")

    @property
    def _dialog(self) -> Dialog | None:
        device = self.device
        return device.dialog if device else None

    @property
    def native_value(self) -> str | None:
        dialog = self._dialog
        if dialog is None:
            return None
        # A state holds at most 255 characters.
        return (dialog.title or dialog.text or dialog.code or f"#{dialog.id}")[:255]

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        dialog = self._dialog
        if dialog is None:
            return None
        return {
            "text": dialog.text,
            "code": dialog.code,
            "buttons": list(dialog.buttons),
            "labels": list(dialog.labels),
            "dialog_id": dialog.id,
        }


class ObjectsSensor(PrusaConnectEntity, SensorEntity):
    """How many objects the print has that the printer can skip one by one.

    The ``objects`` attribute lists each of them by id, with its name, whether
    the printer skips it and its outline on the bed (``[x, y]`` points in
    millimetres from the bed's origin, ``None`` when the file gives none), and
    is left out of the recorder. The printer
    keeps the set after the print ends, until the next print starts. The state
    is unknown while the printer has said nothing about objects, and 0 for a
    print whose file labels none. ``prusa_connect.cancel_object`` skips one.

    Prusa firmware reports the objects without names, so the names and the
    outlines are the ones the slicer wrote in the file, read from the printer
    once per print.
    """

    _attr_translation_key = "objects"
    _unrecorded_attributes = frozenset({"objects"})

    def __init__(self, coordinator: PrusaConnectCoordinator, device: Device) -> None:
        super().__init__(coordinator, device, "objects")

    @property
    def _objects(self) -> tuple[JobObject, ...] | None:
        device = self.device
        return device.job_objects if device else None

    @property
    def native_value(self) -> int | None:
        objects = self._objects
        return len(objects) if objects is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        device, objects = self.device, self._objects
        if device is None or objects is None:
            return None
        labels = self.coordinator.object_labels(device)
        names = labels.names if labels else {}
        outlines = labels.outlines if labels else {}
        return {
            "cancelled": sum(1 for o in objects if o.cancelled),
            "objects": [
                {
                    "id": o.id,
                    "name": o.name or names.get(o.id),
                    "cancelled": o.cancelled,
                    "outline": _outline(outlines.get(o.id)),
                }
                for o in objects
            ],
        }


def _outline(points: tuple[tuple[float, float], ...] | None) -> list[list[float]] | None:
    """An outline as ``[x, y]`` pairs to a tenth of a millimetre, enough to draw it."""
    if not points:
        return None
    return [[round(x, 1), round(y, 1)] for x, y in points]
