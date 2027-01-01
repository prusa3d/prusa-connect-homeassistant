"""The entities that show the print file and the PrusaSlicer connection of a printer."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime
from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import EntityCategory
from homeassistant.util import dt as dt_util

from .coordinator import PrusaConnectCoordinator
from .entity import PrusaConnectEntity
from .library import Device
from .print_files import FILE_STATES, FileStatus, print_files


class PrintFileEntity(PrusaConnectEntity):
    """Stays available while the printer is away: it reports on the server."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: PrusaConnectCoordinator, device: Device, key: str) -> None:
        super().__init__(coordinator, device, key)
        self._attr_translation_key = key

    @property
    def status(self) -> FileStatus | None:
        files = print_files(self.coordinator)
        return files.status.get(self.device_id) if files else None

    @property
    def available(self) -> bool:
        return self.coordinator.last_update_success and self.device is not None and self.status is not None


class PrintFileSensor(PrintFileEntity, SensorEntity):
    """Whether there is a copy of the running or last print's file."""

    _attr_device_class = SensorDeviceClass.ENUM

    def __init__(self, coordinator: PrusaConnectCoordinator, device: Device) -> None:
        super().__init__(coordinator, device, "print_file")
        self._attr_options = list(FILE_STATES)

    @property
    def native_value(self) -> str | None:
        return self.status.state if self.status else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        job = self.status.job if self.status else None
        return {"file_name": job.display_name, "size": job.size} if job else None


class SlicerLinkSensor(PrintFileEntity, SensorEntity):
    """When PrusaSlicer 2 last used the printer through the server."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, coordinator: PrusaConnectCoordinator, device: Device) -> None:
        super().__init__(coordinator, device, "slicer_link")

    @property
    def native_value(self) -> datetime | None:
        link = self.status.link if self.status else None
        return dt_util.parse_datetime(link.seen_at) if link and link.seen_at else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        # The key can operate the printer: it belongs in no state everybody may read.
        link = self.status.link if self.status else None
        return {"address": link.url} if link else None


class SaveToStorageBinarySensor(PrintFileEntity, BinarySensorEntity):
    """Whether the server keeps the files PrusaSlicer sends (*Save to storage*)."""

    def __init__(self, coordinator: PrusaConnectCoordinator, device: Device) -> None:
        super().__init__(coordinator, device, "save_to_storage")

    @property
    def is_on(self) -> bool | None:
        link = self.status.link if self.status else None
        return link.keep if link else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        link = self.status.link if self.status else None
        place = "/".join(part for part in (link.storage, link.folder) if part) if link else ""
        return {"storage": place} if place else None


def print_file_sensors(coordinator: PrusaConnectCoordinator, device: Device) -> Iterator[PrintFileEntity]:
    if print_files(coordinator) is not None:
        yield PrintFileSensor(coordinator, device)
        yield SlicerLinkSensor(coordinator, device)


def print_file_binary_sensors(
    coordinator: PrusaConnectCoordinator, device: Device
) -> Iterator[PrintFileEntity]:
    if print_files(coordinator) is not None:
        yield SaveToStorageBinarySensor(coordinator, device)
