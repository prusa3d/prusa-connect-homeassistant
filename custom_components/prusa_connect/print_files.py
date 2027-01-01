"""The print file of each printer, fetched from the server and kept as a copy.

The 3D printer card draws the part and the head's path from it. Everything is
read with the token of the config entry; nothing is written to the server. The
copies outlive the server's own file, so the card still works after somebody
deleted it there.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import BinaryIO
from uuid import uuid4

from aiohttp import web
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.http import KEY_HASS, HomeAssistantView
from homeassistant.util.hass_dict import HassKey

from .const import (
    CONF_PRINT_FILES,
    DEFAULT_PRINT_FILES,
    DOMAIN,
    PRINT_FILE_EXTENSIONS,
    PRINT_FILE_FOLDER,
    PRINT_FILE_INTERVAL,
    PRINT_FILE_MAX_COUNT,
    PRINT_FILE_MAX_SIZE,
    PRINT_FILE_MAX_TOTAL,
)
from .coordinator import PrusaConnectConfigEntry, PrusaConnectCoordinator
from .library import Device, PrintJob, PrusaConnectError, SlicerLink, StorageEntry

_LOGGER = logging.getLogger(__name__)

# The states of the sensor.
STORED = "stored"
MISSING = "missing"
NO_PRINT = "no_print"
FAILED = "failed"
FILE_STATES = (STORED, MISSING, NO_PRINT, FAILED)

MAX_FOLDERS = 200
# How long a file that is on no storage is not looked for again: each search
# walks every folder, so the pause doubles.
RETRY_FIRST = 30.0
RETRY_MAX = 600.0
# A job that names no size could be another part under the same name: the
# server is asked again after this long.
TRUST_UNSIZED = 60.0


class PrintFileMissingError(Exception):
    """The file is on no storage of the server."""


def base_name(name: str) -> str:
    """The name without folder and copy number: the server keeps a second ``a.gcode`` as ``a[1].gcode``."""
    stem, extension = os.path.splitext(name.replace("\\", "/").rsplit("/", 1)[-1])
    return (re.sub(r"\[\d+\]$", "", stem) + extension).casefold()


def pick_file[FileT: StorageEntry](job: PrintJob, files: Iterable[FileT]) -> FileT | None:
    """The file of a job: the size decides, then the exact name, then the newest.

    When the printer named a size, a file of another size is another part.
    """
    wanted = base_name(job.display_name)
    matches = [f for f in files if base_name(f.name) == wanted and (not job.size or f.size == job.size)]
    return max(
        matches,
        key=lambda f: (f.name.casefold() == job.display_name.casefold(), f.modified),
        default=None,
    )


class Store:
    """The copies on disk. Its methods block, except where they say otherwise."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.locks: dict[Path, asyncio.Lock] = {}

    def path(self, job: PrintJob) -> Path:
        key = hashlib.sha256(f"{base_name(job.display_name)}|{job.size or 0}".encode()).hexdigest()[:32]
        return self.folder / f"{key}.print"

    def find(self, job: PrintJob) -> Path | None:
        path = self.path(job)
        try:
            os.utime(path)  # the least recently used copies go first
        except OSError:
            return None
        return path

    def prepare(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        self.clean_up()

    def open_part(self, target: Path) -> tuple[Path, BinaryIO]:
        part = target.with_name(f"{target.stem}.{uuid4().hex}.part")
        return part, part.open("wb")

    def clean_up(self) -> None:
        """Drop abandoned downloads and the oldest copies beyond the limits."""
        for part in self.folder.glob("*.part"):
            if time.time() - part.stat().st_mtime > 3600:
                part.unlink(missing_ok=True)
        files = sorted(
            ((p, p.stat()) for p in self.folder.glob("*.print")), key=lambda f: f[1].st_mtime, reverse=True
        )
        total = 0
        for index, (path, stat) in enumerate(files):
            total += stat.st_size
            if index and (index >= PRINT_FILE_MAX_COUNT or total > PRINT_FILE_MAX_TOTAL):
                path.unlink(missing_ok=True)


@dataclass(slots=True)
class FileStatus:
    """What the entities of one printer show."""

    state: str
    job: PrintJob | None = None
    link: SlicerLink | None = None


@dataclass(slots=True)
class _Misses:
    until: float
    pause: float


@dataclass(slots=True)
class PrintFiles:
    """The print files of one Prusa Connect server."""

    hass: HomeAssistant
    coordinator: PrusaConnectCoordinator
    store: Store
    status: dict[str, FileStatus] = field(default_factory=dict)
    _misses: dict[Path, _Misses] = field(default_factory=dict)
    _fetched: dict[Path, float] = field(default_factory=dict)

    async def job(self, device_id: str) -> PrintJob | None:
        """The current print, or else the last one."""
        jobs = await self.coordinator.client.jobs(device_id)
        job = jobs.current or jobs.last
        return job if job and job.display_name else None

    async def fetch(self, job: PrintJob) -> Path:
        """The copy of a job's file, downloaded when there is none.

        Raises :class:`PrintFileMissingError` when no storage of the server has it.
        """
        target = self.store.path(job)
        async with self.store.locks.setdefault(target, asyncio.Lock()):
            now = time.monotonic()
            copy = await self.hass.async_add_executor_job(self.store.find, job)
            if copy and (job.size or now - self._fetched.get(target, -TRUST_UNSIZED) < TRUST_UNSIZED):
                return copy
            misses = self._misses.get(target)
            if misses and now < misses.until:
                if copy:
                    return copy
                raise PrintFileMissingError(job.display_name)
            found = await self._search(job)
            if found is None:
                pause = min(misses.pause * 2, RETRY_MAX) if misses else RETRY_FIRST
                self._misses[target] = _Misses(now + pause, pause)
                if copy:
                    return copy
                raise PrintFileMissingError(job.display_name)
            await self._download(*found, target)
            self._misses.pop(target, None)
            self._fetched[target] = time.monotonic()
            return target

    async def _search(self, job: PrintJob) -> tuple[str, StorageEntry] | None:
        client = self.coordinator.client
        where: dict[int, str] = {}
        files: list[StorageEntry] = []
        for storage in await client.storages():
            if not storage.browse:
                continue
            folders, visited = [""], 0
            while folders and visited < MAX_FOLDERS:
                visited += 1
                try:
                    entries = await client.storage_files(storage.name, folders.pop(0))
                except PrusaConnectError as err:
                    # One storage that does not answer must not hide the others.
                    _LOGGER.debug("Storage %s could not be read: %s", storage.name, err)
                    break
                for entry in entries:
                    if entry.folder:
                        folders.append(entry.path)
                    elif (
                        entry.name.lower().endswith(PRINT_FILE_EXTENSIONS)
                        and 0 < entry.size <= PRINT_FILE_MAX_SIZE
                    ):
                        files.append(entry)
                        where[id(entry)] = storage.name
        match = pick_file(job, files)
        return (where[id(match)], match) if match else None

    async def _download(self, storage: str, entry: StorageEntry, target: Path) -> None:
        run = self.hass.async_add_executor_job
        part, file = await run(self.store.open_part, target)
        size = 0
        try:
            try:
                async for chunk in self.coordinator.client.download(storage, entry.path):
                    size += len(chunk)
                    if size > entry.size:
                        break
                    await run(file.write, chunk)
            finally:
                await run(file.close)
            if size != entry.size:
                raise PrusaConnectError(f"{entry.name} came with another size than listed")
            await run(os.replace, part, target)
        finally:
            await run(lambda: part.unlink(missing_ok=True))
        await run(self.store.clean_up)

    async def _file_status(self, device: Device) -> FileStatus:
        job: PrintJob | None = None
        try:
            job = await self.job(device.id)
            if job is None:
                return FileStatus(NO_PRINT)
            if device.job is not None and device.job.running:
                # Fetched right away, before somebody deletes it on the server.
                await self.fetch(job)
            elif not await self.hass.async_add_executor_job(self.store.path(job).is_file):
                return FileStatus(NO_PRINT, job)
        except PrintFileMissingError:
            return FileStatus(MISSING, job)
        except (PrusaConnectError, OSError) as err:
            _LOGGER.debug("The print file of %s was not fetched: %s", device.id, err)
            return FileStatus(FAILED, job)
        return FileStatus(STORED, job)

    async def _link(self, device_id: str) -> SlicerLink | None:
        try:
            return await self.coordinator.client.slicer_link(device_id)
        except PrusaConnectError as err:
            # Not every server has the PrusaSlicer 2 Connector.
            _LOGGER.debug("The PrusaSlicer 2 Connector did not answer: %s", err)
            return None

    async def refresh(self, _now: datetime | None = None) -> None:
        """Fetch the files of running prints and update what the entities show."""
        if not self.coordinator.last_update_success:
            return
        devices = list(self.coordinator.data.devices.values())
        for device in devices:
            status = await self._file_status(device)
            status.link = await self._link(device.id)
            self.status[device.id] = status
        for gone in self.status.keys() - {device.id for device in devices}:
            del self.status[gone]
        self.coordinator.async_update_listeners()


DATA_STORE: HassKey[Store] = HassKey(f"{DOMAIN}_print_file_store")
DATA_PRINT_FILES: HassKey[dict[str, PrintFiles]] = HassKey(f"{DOMAIN}_print_files")


def print_files(coordinator: PrusaConnectCoordinator) -> PrintFiles | None:
    """The print files of this server, or nothing while they are switched off."""
    return coordinator.hass.data.get(DATA_PRINT_FILES, {}).get(coordinator.config_entry.entry_id)


class PrintFileView(HomeAssistantView):
    """The file of a printer's current or last print, for people signed in to Home Assistant."""

    url = f"/api/{DOMAIN}/print_file/{{device_id}}"
    name = f"api:{DOMAIN}:print_file"

    async def get(self, request: web.Request, device_id: str) -> web.StreamResponse:
        hass = request.app[KEY_HASS]
        found = _find_printer(hass, device_id)
        if found is None:
            return self.json_message("Not a printer of Prusa Connect", 404, "no_printer")
        coordinator, server_id = found
        files = print_files(coordinator)
        if files is None:
            return self.json_message("Print files are switched off", 404, "disabled")
        try:
            job = await files.job(server_id)
            wanted = request.query.get("name")
            # The server may be at the next print already: rather no file than a wrong one.
            if job is None or (wanted and base_name(wanted) != base_name(job.display_name)):
                return self.json_message("The server reports another print", 404, "other_print")
            path = await files.fetch(job)
        except PrintFileMissingError:
            return self.json_message("The file is on no storage of the server", 404, "not_stored")
        except (PrusaConnectError, OSError) as err:
            _LOGGER.warning("The print file could not be fetched: %s", err)
            return self.json_message("Prusa Connect did not hand out the file", 502, "server")
        return web.FileResponse(
            path,
            headers={"Content-Type": "application/octet-stream", "Cache-Control": "private, no-cache"},
        )


def _find_printer(hass: HomeAssistant, device_id: str) -> tuple[PrusaConnectCoordinator, str] | None:
    """The server, and the printer's id there, of a Home Assistant device."""
    entry = dr.async_get(hass).async_get(device_id)
    if entry is None:
        return None
    config_entry: PrusaConnectConfigEntry
    for config_entry in hass.config_entries.async_entries(DOMAIN):
        if config_entry.state is not ConfigEntryState.LOADED:
            continue
        coordinator = config_entry.runtime_data
        for server_id in coordinator.data.devices:
            if coordinator.device_identifier(server_id) in entry.identifiers:
                return coordinator, server_id
    return None


async def async_setup_print_files(hass: HomeAssistant, entry: PrusaConnectConfigEntry) -> None:
    """Start fetching print files, unless switched off."""
    if DATA_STORE not in hass.data:
        hass.data[DATA_STORE] = Store(Path(hass.config.path(PRINT_FILE_FOLDER)))
        if "http" in hass.config.components:  # always, outside of tests
            hass.http.register_view(PrintFileView())

    if not entry.options.get(CONF_PRINT_FILES, DEFAULT_PRINT_FILES):
        return
    files = PrintFiles(hass, entry.runtime_data, hass.data[DATA_STORE])
    await hass.async_add_executor_job(files.store.prepare)
    hass.data.setdefault(DATA_PRINT_FILES, {})[entry.entry_id] = files

    def _remove() -> None:
        hass.data[DATA_PRINT_FILES].pop(entry.entry_id, None)

    entry.async_on_unload(_remove)
    # In the background: a large file must not hold up the start.
    entry.async_create_background_task(hass, files.refresh(), f"{DOMAIN} print files")
    entry.async_on_unload(
        async_track_time_interval(hass, files.refresh, PRINT_FILE_INTERVAL, cancel_on_shutdown=True)
    )
