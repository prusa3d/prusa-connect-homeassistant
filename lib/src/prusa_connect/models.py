"""Typed models for the parts of the Prusa Connect API this library uses.

The shapes follow the OpenAPI document served at ``/openapi.json`` (API v1).
Only the members a client needs are modelled; everything else stays reachable
through the raw dictionaries.

A device's live readings are a flat state tree keyed by path, such as
``/tools/0/nozzle_temp``. The event stream patches that tree one path at a
time, so :class:`Device` keeps the tree and derives every reading, including
the tool tree, from it. A path that is absent is unknown and is never read as
zero, false or "nothing loaded".
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .printer_texts import BUTTONS, CODES

# Verbs this library knows by name. Every verb is a capability key, and a
# device lists the ones it accepts in ``capabilities``.
VERB_PAUSE_PRINT = "core.command.pause_print"
VERB_RESUME_PRINT = "core.command.resume_print"
VERB_STOP_PRINT = "core.command.stop_print"
VERB_SET_NOZZLE_TEMPERATURE = "core.command.set_nozzle_temperature"
VERB_SET_BED_TEMPERATURE = "core.command.set_bed_temperature"
VERB_SET_SPEED = "core.command.set_speed"
# Presses a button of the dialog a printer shows, named by its label.
VERB_DIALOG_ACTION = "core.command.dialog_action"
# Skips one object of the print for the rest of it, by the object's id.
VERB_CANCEL_OBJECT = "core.command.cancel_object"

# The argument that names the head a per-tool verb addresses. Its value is the
# 0-based head index, the same number as the head's tool id.
ARG_TOOL = "tool"

# Event types this library reacts to.
EVENT_TELEMETRY = "com.prusa.connect.device.telemetry.sampled"
EVENT_ARRIVED = "com.prusa.connect.device.arrived"
EVENT_DEPARTED = "com.prusa.connect.device.departed"
EVENT_PRESENCE = "com.prusa.connect.device.presence.changed"
EVENT_RECORD = "com.prusa.connect.device.record.changed"
EVENT_JOB_STARTED = "com.prusa.connect.device.job.started"
EVENT_JOB_SETTLED = "com.prusa.connect.device.job.settled"
EVENT_CONTINUITY_LOST = "com.prusa.connect.stream.continuity.lost"
EVENT_AUTH_EXPIRED = "prusa-connect.auth.expired"

TOOL_TYPE_HEAD = "FFF_PRINT_HEAD"
TOOL_TYPE_SLOT = "FFF_FEEDER_SLOT"

_TOOL_ID = re.compile(r"^(0|[1-9][0-9]*)(?:\.(0|[1-9][0-9]*))?$")
_TOOLS_PREFIX = "/tools/"
_MATERIAL = "material_package_instance/package/material/abbreviation"


def _float(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value)


def _bool(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def _str(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _datetime(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def parse_tool_id(tool_id: str) -> tuple[int, int | None] | None:
    """Split a tool id such as ``0`` or ``0.2`` into head and slot.

    Returns ``None`` for a string that is not a tool id.
    """
    match = _TOOL_ID.match(tool_id)
    if match is None:
        return None
    slot = match.group(2)
    return int(match.group(1)), (int(slot) if slot is not None else None)


@dataclass(frozen=True, slots=True)
class Health:
    """The answer of ``GET /api/v1/health``."""

    status: str
    version: str
    # The server's own id: random, written on its first start, kept across
    # restarts and address changes. The mDNS record carries it as ``id``.
    instance_id: str | None = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Health:
        return cls(
            status=str(data.get("status", "")),
            version=str(data.get("version", "")),
            instance_id=_str(data.get("instance_id")) or None,
        )


@dataclass(frozen=True, slots=True)
class AppPairing:
    """The answer of ``POST /api/v1/auth/app-pairings`` (RFC 8628 device authorization).

    ``device_code`` is secret and stays with the app. ``user_code`` and
    ``verification_uri_complete`` are what the person sees.
    """

    device_code: str
    user_code: str
    verification_uri: str
    verification_uri_complete: str
    expires_in: int
    interval: int

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> AppPairing:
        verification_uri = str(data.get("verification_uri", ""))
        return cls(
            device_code=str(data["device_code"]),
            user_code=str(data["user_code"]),
            verification_uri=verification_uri,
            verification_uri_complete=str(data.get("verification_uri_complete") or verification_uri),
            expires_in=_int(data.get("expires_in")) or 600,
            interval=_int(data.get("interval")) or 5,
        )


@dataclass(frozen=True, slots=True)
class SetupStatus:
    """The subset of ``GET /api/v1/setup`` a client uses: has the first run finished?

    ``mode`` is ``required`` when every caller needs a credential and ``open``
    when the server serves every request without one.
    """

    done: bool
    mode: str | None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> SetupStatus:
        return cls(done=data.get("state") == "done", mode=_str(data.get("mode")))


@dataclass(frozen=True, slots=True)
class AppSettings:
    """The subset of ``GET /api/v1/ui`` a client uses."""

    title: str
    enabled: bool
    default_language: str

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> AppSettings:
        return cls(
            title=str(data.get("title", "")),
            enabled=bool(data.get("enabled", False)),
            default_language=str(data.get("default_language", "")),
        )


@dataclass(frozen=True, slots=True)
class BuildVolume:
    """The space a print may fill, in millimetres."""

    x_mm: float
    y_mm: float
    z_mm: float


@dataclass(frozen=True, slots=True)
class Feeder:
    """The feeder on a head, such as a multi-material unit."""

    slot_count: int
    type: str | None = None
    model: str | None = None
    base_model: str | None = None
    mmu_progress_code: int | None = None
    mmu_command_in_progress: str | None = None


@dataclass(frozen=True, slots=True)
class Tool:
    """One head or feeder slot of the tool tree.

    ``nozzle_target_temp`` is ``0`` while the heater is off and ``None`` when
    the printer has not said. ``material`` is ``""`` when nothing is loaded and
    ``None`` when the printer has not said.
    """

    id: str
    head: int
    slot: int | None
    enabled: bool = True
    type: str | None = None
    active: bool | None = None
    nozzle_temp: float | None = None
    nozzle_target_temp: float | None = None
    print_fan_rpm: float | None = None
    heatbreak_fan_rpm: float | None = None
    nozzle_diameter: float | None = None
    nozzle_hardened: bool | None = None
    nozzle_high_flow: bool | None = None
    nozzle_high_temp: bool | None = None
    material: str | None = None
    consumed_weight: float | None = None
    odometer_e: float | None = None
    odometer_weight: float | None = None
    feeder: Feeder | None = None

    @property
    def is_head(self) -> bool:
        """Whether this is a head rather than a feeder slot."""
        return self.slot is None

    @property
    def head_id(self) -> str:
        """The tool id of the head this tool is, or sits on."""
        return str(self.head)


@dataclass(frozen=True, slots=True)
class ToolTree:
    """Every tool a printer reported, keyed by tool id."""

    tools: dict[str, Tool] = field(default_factory=dict)
    tool_count: int | None = None
    gcode_tool_map: dict[str, str] = field(default_factory=dict)

    @property
    def heads(self) -> list[Tool]:
        """The heads, in head order."""
        return sorted((t for t in self.tools.values() if t.is_head), key=lambda t: t.head)

    def slots(self, head: int) -> list[Tool]:
        """The feeder slots of one head, in slot order."""
        return sorted(
            (t for t in self.tools.values() if t.head == head and t.slot is not None),
            key=lambda t: t.slot or 0,
        )

    @property
    def active_head(self) -> Tool | None:
        """The head printing now: the active enabled head, else head 0."""
        for head in self.heads:
            if head.enabled and head.active:
                return head
        return self.tools.get("0")

    @classmethod
    def from_state(cls, state: Mapping[str, Any]) -> ToolTree:
        """Read the tool tree out of a flat state tree."""
        members: dict[str, dict[str, Any]] = {}
        gcode_map: dict[str, str] = {}
        for path, value in state.items():
            if path.startswith("/gcode_tool_map/"):
                if isinstance(value, str):
                    gcode_map[path.removeprefix("/gcode_tool_map/")] = value
                continue
            if not path.startswith(_TOOLS_PREFIX):
                continue
            tool_id, _, member = path.removeprefix(_TOOLS_PREFIX).partition("/")
            if member and parse_tool_id(tool_id) is not None:
                members.setdefault(tool_id, {})[member] = value
        tools = {tool_id: _tool_from_members(tool_id, m) for tool_id, m in members.items()}
        return cls(tools=tools, tool_count=_int(state.get("/tool_count")), gcode_tool_map=gcode_map)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> ToolTree:
        """Read the ``tools`` member of a device record.

        A tool the printer switched off is ``null`` there; it comes back as a
        tool with ``enabled`` false.
        """
        tools: dict[str, Tool] = {}
        for tool_id, raw in (data.get("tools") or {}).items():
            parsed = parse_tool_id(tool_id)
            if parsed is None:
                continue
            head, slot = parsed
            if raw is None:
                tools[tool_id] = Tool(id=tool_id, head=head, slot=slot, enabled=False)
                continue
            features = raw.get("features") or {}
            feeder_raw = raw.get("feeder")
            feeder = None
            if isinstance(feeder_raw, Mapping):
                feeder = Feeder(
                    slot_count=int(feeder_raw.get("slot_count", 0)),
                    type=_str(feeder_raw.get("type")),
                    model=_str(feeder_raw.get("model")),
                    base_model=_str(feeder_raw.get("base_model")),
                    mmu_progress_code=_int(feeder_raw.get("mmu_progress_code")),
                    mmu_command_in_progress=_str(feeder_raw.get("mmu_command_in_progress")),
                )
            material: str | None = None
            if "material_package_instance" in raw:
                mpi = raw["material_package_instance"]
                material = str(mpi["package"]["material"]["abbreviation"]) if isinstance(mpi, Mapping) else ""
            target: float | None = None
            if "nozzle_target_temp" in raw:
                target = _float(raw["nozzle_target_temp"]) or 0.0
            tools[tool_id] = Tool(
                id=tool_id,
                head=head,
                slot=slot,
                type=_str(raw.get("type")),
                active=_bool(raw.get("active")),
                nozzle_temp=_float(raw.get("nozzle_temp")),
                nozzle_target_temp=target,
                print_fan_rpm=_float(raw.get("print_fan_rpm")),
                heatbreak_fan_rpm=_float(raw.get("heatbreak_fan_rpm")),
                nozzle_diameter=_float(features.get("nozzle_diameter")),
                nozzle_hardened=_bool(features.get("nozzle_hardened")),
                nozzle_high_flow=_bool(features.get("nozzle_high_flow")),
                nozzle_high_temp=_bool(features.get("nozzle_high_temp")),
                material=material,
                consumed_weight=_float(raw.get("consumed_weight")),
                odometer_e=_float(raw.get("odometer_e")),
                odometer_weight=_float(raw.get("odometer_weight")),
                feeder=feeder,
            )
        return cls(
            tools=tools,
            tool_count=_int(data.get("tool_count")),
            gcode_tool_map=dict(data.get("gcode_tool_map") or {}),
        )


def _tool_from_members(tool_id: str, m: Mapping[str, Any]) -> Tool:
    parsed = parse_tool_id(tool_id)
    assert parsed is not None
    head, slot = parsed
    enabled = m.get("enabled")
    if enabled is False:
        return Tool(id=tool_id, head=head, slot=slot, enabled=False)
    feeder = None
    slot_count = _int(m.get("feeder/slot_count"))
    if slot_count:
        feeder = Feeder(
            slot_count=slot_count,
            type=_str(m.get("feeder/type")),
            model=_str(m.get("feeder/model")),
            base_model=_str(m.get("feeder/base_model")),
            mmu_progress_code=_int(m.get("feeder/mmu_progress_code")),
            mmu_command_in_progress=_str(m.get("feeder/mmu_command_in_progress")),
        )
    return Tool(
        id=tool_id,
        head=head,
        slot=slot,
        type=_str(m.get("type")),
        active=_bool(m.get("active")),
        nozzle_temp=_float(m.get("nozzle_temp")),
        nozzle_target_temp=_float(m.get("nozzle_target_temp")),
        print_fan_rpm=_float(m.get("print_fan_rpm")),
        heatbreak_fan_rpm=_float(m.get("heatbreak_fan_rpm")),
        nozzle_diameter=_float(m.get("features/nozzle_diameter")),
        nozzle_hardened=_bool(m.get("features/nozzle_hardened")),
        nozzle_high_flow=_bool(m.get("features/nozzle_high_flow")),
        nozzle_high_temp=_bool(m.get("features/nozzle_high_temp")),
        material=_str(m.get(_MATERIAL)),
        consumed_weight=_float(m.get("consumed_weight")),
        odometer_e=_float(m.get("odometer_e")),
        odometer_weight=_float(m.get("odometer_weight")),
        feeder=feeder,
    )


_JOB_OBJECTS = "/job/objects"


@dataclass(frozen=True, slots=True)
class JobObject:
    """One object of a print that the printer can skip while it prints the rest.

    ``id`` is the printer's own number for the object, the one
    ``core.command.cancel_object`` takes. ``name`` is the printer's label for
    it, absent for a printer that reports none (Prusa firmware sends none).
    """

    id: int
    name: str | None
    cancelled: bool

    @classmethod
    def from_dict(cls, data: Any) -> JobObject | None:
        """One object, or ``None`` for an entry without a numeric id."""
        if not isinstance(data, Mapping):
            return None
        object_id = data.get("id")
        if isinstance(object_id, bool) or not isinstance(object_id, int):
            return None
        return cls(
            id=object_id,
            name=_str(data.get("name")) or None,
            cancelled=data.get("cancelled") is True,
        )


def job_objects(value: Any) -> tuple[JobObject, ...] | None:
    """The objects of a print, ordered by id, from the array the server reports.

    ``None`` for a value that is not an array: the printer said nothing about
    objects. An empty tuple is a print with no labelled objects. Two entries
    for one id keep the later one, as the server does.
    """
    if not isinstance(value, list):
        return None
    by_id: dict[int, JobObject] = {}
    for item in value:
        parsed = JobObject.from_dict(item)
        if parsed is not None:
            by_id[parsed.id] = parsed
    return tuple(by_id[i] for i in sorted(by_id))


def _outline(value: Any) -> tuple[tuple[float, float], ...]:
    """The points of one outline, leaving out any that is not a pair of numbers."""
    points: list[tuple[float, float]] = []
    for point in value if isinstance(value, list) else ():
        if not isinstance(point, Mapping):
            continue
        x, y = _float(point.get("x")), _float(point.get("y"))
        if x is not None and y is not None:
            points.append((x, y))
    return tuple(points)


@dataclass(frozen=True, slots=True)
class FileObjects:
    """The objects a print file labels, as the printer read them out of its header.

    ``names`` maps each object's id, the one the cancel verb takes, to the label
    the slicer gave it, such as ``Cube (Instance 2)``. ``outlines`` maps it to
    the object's outline on the bed, as ``(x, y)`` points in millimetres from
    the bed's origin, for the objects the file outlines. ``reading`` is true
    while the printer reads the file again: the objects are then what the
    server held before, which may belong to an older file of the same name.
    ``failed`` is true when the last read failed.
    """

    path: str
    names: Mapping[int, str]
    outlines: Mapping[int, tuple[tuple[float, float], ...]] = field(default_factory=dict)
    reading: bool = False
    failed: bool = False

    @classmethod
    def from_listing(cls, path: str, data: Mapping[str, Any]) -> FileObjects:
        """Read the objects off the server's answer about one file."""
        directory = data.get("directory")
        raw = directory.get("objects") if isinstance(directory, Mapping) else None
        names: dict[int, str] = {}
        outlines: dict[int, tuple[tuple[float, float], ...]] = {}
        for item in raw if isinstance(raw, list) else ():
            if not isinstance(item, Mapping):
                continue
            object_id = item.get("id")
            if isinstance(object_id, bool) or not isinstance(object_id, int):
                continue
            name = _str(item.get("name"))
            if name:
                names[object_id] = name
            outline = _outline(item.get("outline"))
            if outline:
                outlines[object_id] = outline
        return cls(
            path=path,
            names=names,
            outlines=outlines,
            reading=data.get("reading") is True,
            failed=isinstance(data.get("fault"), Mapping),
        )


@dataclass(frozen=True, slots=True)
class JobSummary:
    """The print a device last reported."""

    id: str
    display_name: str
    path: str
    state: str
    progress: float
    time_remaining_ms: int
    running: bool
    # The objects the printer can skip one by one, and how many it reported,
    # which can be more than the server keeps. Both ``None`` when it said nothing.
    objects: tuple[JobObject, ...] | None = None
    object_count: int | None = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> JobSummary:
        return cls(
            id=str(data.get("id", "")),
            display_name=str(data.get("display_name", "")),
            path=str(data.get("path", "")),
            state=str(data.get("state", "")),
            progress=float(data.get("progress", 0)),
            time_remaining_ms=int(data.get("time_remaining_ms", 0)),
            running=bool(data.get("running", False)),
            objects=job_objects(data.get("objects")),
            object_count=_int(data.get("object_count")),
        )


@dataclass(frozen=True, slots=True)
class DeviceJob:
    """One print the server recorded on a device, as its job history lists it.

    ``ended`` and ``outcome`` are absent while the print runs. ``outcome`` is
    one of ``finished``, ``failed``, ``cancelled`` and ``unknown``.
    """

    id: str
    device_id: str
    path: str
    display_name: str
    state: str
    progress: float | None
    started: datetime | None
    ended: datetime | None
    outcome: str | None

    @property
    def name(self) -> str:
        """The name the machine shows for the file, or the file's own name."""
        return self.display_name or self.path.rsplit("/", 1)[-1]

    @property
    def duration(self) -> float | None:
        """How long the print ran, in seconds, once it has ended."""
        if self.started is None or self.ended is None:
            return None
        return (self.ended - self.started).total_seconds()

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> DeviceJob:
        return cls(
            id=str(data.get("id", "")),
            device_id=str(data.get("device_id", "")),
            path=str(data.get("path", "")),
            display_name=str(data.get("display_name", "")),
            state=str(data.get("state", "")),
            progress=_float(data.get("progress")),
            started=_datetime(data.get("started")),
            ended=_datetime(data.get("ended")),
            outcome=_str(data.get("outcome")),
        )


# A printer's code: a printer number and three digits that say which error it is.
_PRINTER_CODE = re.compile(r"(\d{2})(\d{3})")
# The MMU's number. Its codes are a catalogue of their own.
_MMU = "04"
# The codes some printers have words of their own for, such as "17832" (the XL's
# HEPA filter) for "XX832.p17_41".
_OWN_WORDS = {
    printer + key[2:5]: key for key in CODES if ".p" in key for printer in key.split(".p", 1)[1].split("_")
}


def describe_code(code: str | None) -> tuple[str, str | None] | None:
    """The title and text a printer's screen shows for a code, or ``None`` for one not known.

    A printer sends some dialogs with a code and no words, as Prusa Connect's own
    screens show them: the words come from Prusa-Error-Codes. Newer firmware
    raises codes this library has not heard of.
    """
    parts = _PRINTER_CODE.fullmatch(code or "")
    if parts is None:
        return None
    candidates = [_OWN_WORDS.get(parts[0], parts[0])]
    if parts[1] != _MMU:
        candidates.append(f"XX{parts[2]}")
    return next((CODES[key] for key in candidates if key in CODES), None)


def button_label(button: str) -> str:
    """What the printer's screen says on a dialog button the firmware names ``button``."""
    return BUTTONS.get(button, button)


@dataclass(frozen=True, slots=True)
class Dialog:
    """What a printer shows on its screen while it waits for a person.

    ``title`` and ``text`` are the firmware's words, or the words its screen shows
    for the code when the printer sent none. ``buttons`` are the names the printer
    is sent back, ``labels`` what its screen says on them. ``id`` names the dialog
    when a button of it is pressed with ``core.command.dialog_action``.
    """

    id: int
    code: str | None
    title: str | None
    text: str | None
    buttons: tuple[str, ...]
    labels: tuple[str, ...] = ()

    @classmethod
    def from_state(cls, state: Mapping[str, Any]) -> Dialog | None:
        """The open dialog on a state tree, or ``None`` when none is up."""
        dialog_id = _int(state.get("/dialog/id"))
        if dialog_id is None or dialog_id <= 0:
            return None
        raw_code = state.get("/dialog/code")
        code = str(raw_code) if isinstance(raw_code, (str, int)) and not isinstance(raw_code, bool) else None
        raw_buttons = state.get("/dialog/buttons")
        buttons = tuple(b for b in raw_buttons if isinstance(b, str)) if isinstance(raw_buttons, list) else ()
        title = _str(state.get("/dialog/title")) or None
        text = _str(state.get("/dialog/text")) or None
        described = describe_code(code) if title is None or text is None else None
        if described is not None:
            title = title or described[0]
            text = text or described[1]
        return cls(
            id=dialog_id,
            code=code,
            title=title,
            text=text,
            buttons=buttons,
            labels=tuple(button_label(b) for b in buttons),
        )


@dataclass(slots=True)
class Device:
    """One device record, with its state tree kept current by the caller.

    The record is mutable on purpose: :meth:`apply` patches the state tree
    from a telemetry event and :attr:`connected` follows presence events.
    """

    id: str
    name: str
    kind: str
    vendor: str
    model: str
    firmware: str
    serial: str
    driver: str
    connected: bool
    capabilities: frozenset[str]
    actions: frozenset[str]
    state: dict[str, Any]
    job: JobSummary | None = None
    departed: bool = False
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Device:
        job = data.get("job")
        return cls(
            id=str(data["id"]),
            name=str(data.get("name", "")),
            kind=str(data.get("kind", "printer")),
            vendor=str(data.get("vendor", "")),
            model=str(data.get("model", "")),
            firmware=str(data.get("firmware", "")),
            serial=str(data.get("serial", "")),
            driver=str(data.get("driver", "")),
            connected=bool(data.get("connected", False)),
            capabilities=frozenset(data.get("capabilities") or ()),
            actions=frozenset(data.get("actions") or ()),
            state=dict(data.get("state") or {}),
            job=JobSummary.from_dict(job) if isinstance(job, Mapping) else None,
            departed="departed" in data,
            raw=dict(data),
        )

    def apply(self, path: str, value: Any) -> None:
        """Apply one state patch. A ``None`` value removes the path."""
        if value is None:
            self.state.pop(path, None)
        else:
            self.state[path] = value

    def supports(self, verb: str) -> bool:
        """Whether the device lists this verb among its capabilities."""
        return verb in self.capabilities

    def arguments(self, verb: str) -> list[str]:
        """The argument names the device accepts for a verb, sorted."""
        prefix = verb + "#"
        return sorted(c.removeprefix(prefix) for c in self.capabilities if c.startswith(prefix))

    def may(self, action: str) -> bool:
        """Whether the caller holds an authorization action on this device."""
        return action in self.actions

    @property
    def tools(self) -> ToolTree:
        """The tool tree, read out of the state tree."""
        return ToolTree.from_state(self.state)

    @property
    def printer_state(self) -> str | None:
        """The machine state, in the machine's own vocabulary."""
        return _str(self.state.get("/state"))

    @property
    def bed_temp(self) -> float | None:
        return _float(self.state.get("/temperature/bed"))

    @property
    def bed_target_temp(self) -> float | None:
        return _float(self.state.get("/temperature/bed_target"))

    @property
    def speed(self) -> float | None:
        """The print speed factor, in percent."""
        return _float(self.state.get("/speed"))

    @property
    def flow(self) -> float | None:
        """The flow factor, in percent."""
        return _float(self.state.get("/flow"))

    def axis(self, name: str) -> float | None:
        """The position of one axis (``x``, ``y`` or ``z``), in millimetres."""
        return _float(self.state.get(f"/axis/{name}"))

    @property
    def job_progress(self) -> float | None:
        """How far the current print has got, in percent."""
        return _float(self.state.get("/job/progress"))

    @property
    def job_time_remaining(self) -> int | None:
        """The time the machine thinks is left, in seconds."""
        return _int(self.state.get("/job/time_remaining"))

    @property
    def job_time_printing(self) -> int | None:
        """How long the current print has run, in seconds."""
        return _int(self.state.get("/job/time_printing"))

    @property
    def job_path(self) -> str | None:
        return _str(self.state.get("/job/path"))

    @property
    def dialog(self) -> Dialog | None:
        """The dialog the printer waits on a person to answer, if one is up."""
        return Dialog.from_state(self.state)

    @property
    def job_objects(self) -> tuple[JobObject, ...] | None:
        """The objects of the current or last print that can be skipped one by one.

        The state tree carries what the printer reported last, and the print
        record what the server kept of it. ``None`` when the printer said
        nothing about objects. Prusa firmware keeps the set after a print ends,
        until the next print starts.
        """
        if _JOB_OBJECTS in self.state:
            return job_objects(self.state[_JOB_OBJECTS])
        if self.job is not None and (self.job_path is None or self.job.path == self.job_path):
            return self.job.objects
        return None

    @property
    def job_id(self) -> str | None:
        """The machine's number for the print it reports, as text."""
        value = self.state.get("/job/id")
        if isinstance(value, bool) or not isinstance(value, (str, int)):
            return None
        return str(value)

    @property
    def job_name(self) -> str | None:
        """What the machine shows for the file being printed."""
        path = self.job_path
        if path is None:
            return None
        if self.job is not None and self.job.path == path and self.job.display_name:
            return self.job.display_name
        return path.rsplit("/", 1)[-1] or None

    @property
    def has_job(self) -> bool:
        """Whether the state tree carries a print."""
        return "/job/id" in self.state or "/job/path" in self.state

    @property
    def build_volume(self) -> BuildVolume | None:
        x = _float(self.state.get("/build_volume/x"))
        y = _float(self.state.get("/build_volume/y"))
        z = _float(self.state.get("/build_volume/z"))
        if x is None or y is None or z is None:
            return None
        return BuildVolume(x, y, z)


@dataclass(frozen=True, slots=True)
class Camera:
    """One declared camera."""

    name: str
    device_id: str
    formats: tuple[str, ...]
    serving: bool
    snapshot: bool
    stream: bool
    watch: bool
    min_interval_ms: int | None = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Camera:
        return cls(
            name=str(data["name"]),
            device_id=str(data.get("device_id", "")),
            formats=tuple(data.get("formats") or ()),
            serving=bool(data.get("serving", False)),
            snapshot=bool(data.get("snapshot", False)),
            stream=bool(data.get("stream", False)),
            watch=bool(data.get("watch", False)),
            min_interval_ms=_int(data.get("min_interval_ms")),
        )


@dataclass(frozen=True, slots=True)
class Snapshot:
    """One still image of a camera."""

    content: bytes
    content_type: str
    last_modified: str | None = None


@dataclass(frozen=True, slots=True)
class CommandResult:
    """What the server said about one command."""

    ok: bool
    command_id: str | None = None
    answer: str | None = None
    duplicate: bool = False
    fault_code: str | None = None
    machine_reason: str | None = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> CommandResult:
        return cls(
            ok=bool(data.get("ok", False)),
            command_id=_str(data.get("command_id")),
            answer=_str(data.get("answer")),
            duplicate=bool(data.get("duplicate", False)),
            fault_code=_str(data.get("fault_code")),
            machine_reason=_str(data.get("machine_reason")),
        )


@dataclass(frozen=True, slots=True)
class DeviceStateTransition:
    from_state: str
    to_state: str
    verb: str | None


@dataclass(frozen=True, slots=True)
class DeviceStateKind:
    """The states and transitions one device kind declared."""

    kind: str
    namespace: str
    states: tuple[str, ...]
    display_names: dict[str, str]
    transitions: tuple[DeviceStateTransition, ...]


@dataclass(frozen=True, slots=True)
class DeviceStates:
    """The answer of ``GET /api/v1/vocabularies/device-states``."""

    kinds: tuple[DeviceStateKind, ...] = ()

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> DeviceStates:
        kinds = []
        for item in data.get("items") or ():
            states = [s for s in item.get("states") or () if isinstance(s, Mapping)]
            kinds.append(
                DeviceStateKind(
                    kind=str(item.get("kind", "")),
                    namespace=str(item.get("namespace", "")),
                    states=tuple(str(s["state"]) for s in states),
                    display_names={str(s["state"]): str(s.get("display_name", "")) for s in states},
                    transitions=tuple(
                        DeviceStateTransition(str(t["from"]), str(t["to"]), _str(t.get("verb")))
                        for t in item.get("transitions") or ()
                    ),
                )
            )
        return cls(kinds=tuple(kinds))

    @property
    def states(self) -> set[str]:
        """Every state any kind declared."""
        return {s for k in self.kinds for s in k.states}

    def verbs_from(self, state: str) -> set[str] | None:
        """The verbs that move a device out of ``state``.

        ``None`` means the vocabulary does not know the state, so a client
        cannot tell and should let the server decide.
        """
        known = False
        verbs: set[str] = set()
        for kind in self.kinds:
            if state in kind.states:
                known = True
            for t in kind.transitions:
                if t.from_state == state and t.verb:
                    verbs.add(t.verb)
        return verbs if known else None


@dataclass(frozen=True, slots=True)
class Event:
    """One frame of the event stream: a CloudEvents envelope."""

    type: str
    envelope: dict[str, Any]
    id: str | None = None

    @property
    def data(self) -> dict[str, Any]:
        data = self.envelope.get("data")
        return data if isinstance(data, dict) else {}

    @property
    def subject(self) -> str | None:
        return _str(self.envelope.get("subject"))

    @property
    def device_id(self) -> str | None:
        """The device the event is about, read from ``subject``."""
        subject = self.subject
        if subject and subject.startswith("device:"):
            return subject.removeprefix("device:")
        device_id = self.data.get("device_id")
        return device_id if isinstance(device_id, str) else None

    @property
    def time(self) -> datetime | None:
        return _datetime(self.envelope.get("time"))


@dataclass(frozen=True, slots=True)
class StreamConnected:
    """Yielded each time the event stream (re)connects.

    Telemetry is never replayed, so a reader that cares about current values
    refetches them after every reconnect. ``reconnect`` is false on the first
    connection of a stream.
    """

    reconnect: bool


def devices_by_id(devices: Iterable[Device]) -> dict[str, Device]:
    """Index devices by id."""
    return {d.id: d for d in devices}


# The namespace Prusa Connect serves the simple-queue extension under, the one
# it derives from the module path github.com/prusa3d/simple-queue.
SIMPLE_QUEUE = "com.github.aux.prusa3d.simple-queue"

# The states of a file on a queue. A waiting file has not left for the printer.
QUEUE_WAITING = "waiting"
QUEUE_ACTIVE = frozenset({"sending", "printing"})


@dataclass(frozen=True, slots=True)
class QueueEntry:
    """One file on a printer's queue."""

    id: str
    name: str
    path: str
    state: str
    added_at: datetime | None
    note: str | None
    estimated_seconds: int | None
    material: str | None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> QueueEntry:
        return cls(
            id=str(data.get("id", "")),
            name=str(data.get("name", "")),
            path=str(data.get("path", "")),
            state=str(data.get("state", "")),
            added_at=_datetime(data.get("added_at")),
            note=_str(data.get("note")),
            estimated_seconds=_int(data.get("estimated_seconds")),
            material=_str(data.get("material")),
        )


@dataclass(frozen=True, slots=True)
class PrinterQueue:
    """A printer's queue as the simple-queue extension serves it."""

    device_id: str
    entries: tuple[QueueEntry, ...]
    may_change: bool
    starts_alone: bool
    can_be_ready: bool
    ready: bool
    free: bool

    @property
    def waiting(self) -> tuple[QueueEntry, ...]:
        """The files that wait, in the order they print."""
        return tuple(e for e in self.entries if e.state == QUEUE_WAITING)

    @property
    def active(self) -> QueueEntry | None:
        """The file from the queue on its way to the printer or printing."""
        return next((e for e in self.entries if e.state in QUEUE_ACTIVE), None)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> PrinterQueue:
        printer = data.get("printer")
        printer = printer if isinstance(printer, Mapping) else {}
        entries = [e for e in data.get("entries") or () if isinstance(e, Mapping)]
        return cls(
            device_id=str(data.get("device_id", "")),
            entries=tuple(QueueEntry.from_dict(e) for e in entries),
            may_change=data.get("may_change") is True,
            starts_alone=data.get("starts_alone") is True,
            can_be_ready=printer.get("can_be_ready") is True,
            ready=printer.get("ready") is True,
            free=printer.get("free") is True,
        )
