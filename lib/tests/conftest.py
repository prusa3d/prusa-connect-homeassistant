"""Shared fixtures: a fake Prusa Connect server answering recorded responses."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from typing import Any

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from prusa_connect import PrusaConnect

FIXTURES = Path(__file__).parent / "fixtures"
TOKEN = "pcl_test_token"


def load(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text())


class FakeServer:
    """Holds what the fake server answers and what it was asked."""

    def __init__(self) -> None:
        self.devices: list[dict[str, Any]] = load("devices.json")["items"]
        self.commands: list[tuple[str, dict[str, Any]]] = []
        self.history_requests: list[tuple[str, dict[str, str]]] = []
        self.file_requests: list[tuple[str, dict[str, str]]] = []
        self.file_answer: dict[str, Any] = {
            "directory": {
                "path": "usb/tangle.bgcode",
                "name": "TANGLE~1.BGC",
                "folder": False,
                "objects": [
                    {
                        "id": 0,
                        "name": "Cube",
                        "outline": [{"x": 10, "y": 10}, {"x": 20, "y": 10}, {"x": 15, "y": 18.5}, {"x": 1}],
                    },
                    {"id": 2, "name": "Cube (Instance 2)", "outline": None},
                    {"id": "3", "name": "Not a number"},
                ],
            },
            "items": [],
        }
        self.queue_installed = True
        self.queue_requests: list[tuple[str, str, Any]] = []
        # A problem the queue's actions answer instead: status, code and detail.
        self.queue_problem: tuple[int, str, str] | None = None
        self.command_answer: dict[str, Any] = {"ok": True, "command_id": "cmd-1"}
        self.event_bodies: list[str | int] = []
        self.event_requests: list[dict[str, str]] = []
        self.snapshot_status = 200
        self.pairing_requests: list[dict[str, Any]] = []
        self.pairing_polls: list[dict[str, Any]] = []
        # What each poll answers, in order: a problem code, or a token.
        self.pairing_answers: list[str] = []

    def app(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/api/v1/health", self.health)
        app.router.add_get("/api/v1/ui", self.ui)
        app.router.add_get("/api/v1/setup", self.setup)
        app.router.add_get("/api/v1/devices", self.list_devices)
        app.router.add_get("/api/v1/devices/{id}", self.get_device)
        app.router.add_get("/api/v1/devices/{id}/jobs/history", self.job_history)
        app.router.add_get("/api/v1/devices/{id}/files", self.files)
        queue = "/api/v1/modules/com.github.aux.prusa3d.simple-queue"
        app.router.add_get(f"{queue}/queues", self.queues)
        app.router.add_post(f"{queue}/printers/{{id}}/start", self.queue_action)
        app.router.add_post(f"{queue}/printers/{{id}}/ready", self.queue_action)
        app.router.add_delete(f"{queue}/printers/{{id}}/entries/{{entry}}", self.queue_action)
        app.router.add_post(f"{queue}/printers/{{id}}/entries/{{entry}}/move", self.queue_action)
        app.router.add_post("/api/v1/devices/{id}/commands", self.command)
        app.router.add_get("/api/v1/cameras", self.cameras)
        app.router.add_get("/api/v1/cameras/{name}/snapshot", self.snapshot)
        app.router.add_get("/api/v1/vocabularies/device-states", self.states)
        app.router.add_get("/api/v1/events", self.events)
        app.router.add_post("/api/v1/auth/app-pairings", self.request_pairing)
        app.router.add_post("/api/v1/auth/app-pairings/token", self.collect_pairing)
        return app

    @staticmethod
    def _authorized(request: web.Request) -> bool:
        return request.headers.get("Authorization") == f"Bearer {TOKEN}"

    @staticmethod
    def _problem(status: int, code: str) -> web.Response:
        body = {"code": code, "title": "refused", "status": status, "params": {}, "retryable": False}
        return web.json_response(body, status=status, content_type="application/problem+json")

    async def request_pairing(self, request: web.Request) -> web.Response:
        self.pairing_requests.append(await request.json())
        base = f"http://{request.host}/pair"
        return web.json_response(
            {
                "device_code": "secret-device-code",
                "user_code": "BCDF-GHJK",
                "verification_uri": base,
                "verification_uri_complete": f"{base}?code=BCDF-GHJK",
                "expires_in": 600,
                "interval": 5,
            }
        )

    async def collect_pairing(self, request: web.Request) -> web.Response:
        self.pairing_polls.append(await request.json())
        answer = self.pairing_answers.pop(0)
        if answer.startswith("core."):
            return self._problem(400, answer)
        return web.json_response({"id": "cred-1", "name": "app", "scopes": ["operate"], "token": answer})

    async def health(self, request: web.Request) -> web.Response:
        return web.json_response(load("health.json"))

    async def setup(self, request: web.Request) -> web.Response:
        return web.json_response({"state": "done", "mode": "required", "version": "0.0.0-dev", "steps": []})

    async def ui(self, request: web.Request) -> web.Response:
        return web.json_response(load("ui.json"))

    async def states(self, request: web.Request) -> web.Response:
        return web.json_response(load("device_states.json"))

    async def list_devices(self, request: web.Request) -> web.Response:
        if not self._authorized(request):
            return self._problem(401, "core.auth/TOKEN_INVALID")
        limit = int(request.query.get("limit", "50"))
        offset = int(request.query.get("offset", "0"))
        items = self.devices[offset : offset + limit]
        return web.json_response(
            {"items": items, "total": len(self.devices), "limit": limit, "offset": offset}
        )

    async def get_device(self, request: web.Request) -> web.Response:
        if not self._authorized(request):
            return self._problem(401, "core.auth/TOKEN_INVALID")
        for device in self.devices:
            if device["id"] == request.match_info["id"]:
                return web.json_response(device)
        return self._problem(404, "core.devices/NOT_FOUND")

    async def files(self, request: web.Request) -> web.Response:
        if not self._authorized(request):
            return self._problem(401, "core.auth/TOKEN_INVALID")
        self.file_requests.append((request.match_info["id"], dict(request.query)))
        return web.json_response(self.file_answer)

    async def job_history(self, request: web.Request) -> web.Response:
        if not self._authorized(request):
            return self._problem(401, "core.auth/TOKEN_INVALID")
        self.history_requests.append((request.match_info["id"], dict(request.query)))
        data = load("job_history.json")
        data["items"] = [i for i in data["items"] if i["device_id"] == request.match_info["id"]]
        return web.json_response(data)

    async def queues(self, request: web.Request) -> web.Response:
        if not self._authorized(request):
            return self._problem(401, "core.auth/TOKEN_INVALID")
        if not self.queue_installed:
            return self._problem(404, "core.http/NOT_FOUND")
        return web.json_response(load("queues.json"))

    async def queue_action(self, request: web.Request) -> web.Response:
        if not self._authorized(request):
            return self._problem(401, "core.auth/TOKEN_INVALID")
        body = await request.json() if request.can_read_body else None
        self.queue_requests.append((request.method, request.path.split(".simple-queue", 1)[1], body))
        if self.queue_problem:
            status, code, detail = self.queue_problem
            problem = {"code": code, "title": "refused", "detail": detail, "status": status, "params": {}}
            return web.json_response(problem, status=status, content_type="application/problem+json")
        for queue in load("queues.json")["queues"]:
            if queue["device_id"] == request.match_info["id"]:
                return web.json_response(queue)
        return self._problem(404, "simple-queue/PRINTER_NOT_FOUND")

    async def command(self, request: web.Request) -> web.Response:
        if not self._authorized(request):
            return self._problem(401, "core.auth/TOKEN_INVALID")
        self.commands.append((request.match_info["id"], await request.json()))
        return web.json_response(self.command_answer)

    async def cameras(self, request: web.Request) -> web.Response:
        data = load("cameras.json")
        device = request.query.get("device")
        if device:
            data["items"] = [c for c in data["items"] if c["device_id"] == device]
        return web.json_response(data)

    async def snapshot(self, request: web.Request) -> web.Response:
        if self.snapshot_status != 200:
            return web.Response(status=self.snapshot_status)
        return web.Response(
            body=(FIXTURES / "snapshot.jpg").read_bytes(),
            content_type="image/jpeg",
            headers={"Last-Modified": "Sat, 24 Oct 2026 16:16:38 GMT"},
        )

    async def events(self, request: web.Request) -> web.StreamResponse:
        self.event_requests.append(dict(request.headers))
        if not self._authorized(request):
            return self._problem(401, "core.auth/TOKEN_INVALID")
        body = self.event_bodies.pop(0) if self.event_bodies else ""
        if isinstance(body, int):
            return self._problem(body, "core.test/STATUS")
        response = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await response.prepare(request)
        await response.write(body.encode())
        await response.write_eof()
        return response


@pytest.fixture
def fake() -> FakeServer:
    return FakeServer()


@pytest.fixture
async def server(fake: FakeServer) -> AsyncIterator[TestServer]:
    test_server = TestServer(fake.app())
    await test_server.start_server()
    yield test_server
    await test_server.close()


@pytest.fixture
async def session() -> AsyncIterator[aiohttp.ClientSession]:
    async with aiohttp.ClientSession() as client_session:
        yield client_session


@pytest.fixture
def make_client(server: TestServer, session: aiohttp.ClientSession) -> Callable[..., PrusaConnect]:
    def _make(token: str | None = TOKEN) -> PrusaConnect:
        return PrusaConnect(session, str(server.make_url("/")), token)

    return _make


Factory = Callable[..., Awaitable[Any]]
