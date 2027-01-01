"""Jobs, storages, downloads and the PrusaSlicer link of the client."""

from __future__ import annotations

from collections.abc import AsyncIterator

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from prusa_connect import (
    ApiError,
    AuthenticationError,
    CannotConnectError,
    DeviceJobs,
    NotFoundError,
    PrusaConnect,
    Storage,
    StorageEntry,
)

TOKEN = "pcl_test_token"
CONTENT = b"GCDE" * 100_000


@pytest.fixture
async def server() -> AsyncIterator[TestServer]:
    async def answer(request: web.Request) -> web.StreamResponse:
        if request.headers.get("Authorization") != f"Bearer {TOKEN}":
            return web.json_response({"code": "core.auth/TOKEN_INVALID", "status": 401}, status=401)
        path, asked = request.path, request.query.get("path")
        if path == "/api/v1/devices/a/jobs":
            job = {"display_name": "part.bgcode", "path": "/usb/PART~1.BGC", "size": 5}
            return web.json_response({"current": job, "last": {"display_name": "old.gcode"}})
        if path == "/api/v1/devices/b/jobs":
            return web.json_response({"current": None})
        if path == "/api/v1/modules/com.github.aux.prusa3d.prusaslicer2-connector/printers/a/keep":
            return web.json_response({"on": True, "storage": "local", "folder": "prints"})
        if path == "/api/v1/modules/com.github.aux.prusa3d.prusaslicer2-connector/printers/a/seen":
            return web.json_response({"seen_at": "2026-12-31T10:00:00Z"})
        if path == "/api/v1/storages":
            return web.json_response(
                {"items": [{"name": "local", "display_name": "Local"}, {"name": "x", "browse": False}]}
            )
        if path == "/api/v1/storages/local/files" and asked == "prints & more":
            return web.json_response(
                {
                    "items": [
                        {"name": "sub", "path": "prints & more/sub", "folder": True},
                        {"name": "a.gcode", "path": "prints & more/a.gcode", "size": 7, "modified": "m"},
                    ]
                }
            )
        if path == "/api/v1/storages/local/content":
            if asked == "elsewhere":
                return web.Response(status=307, headers={"Location": "http://other.invalid/file"})
            if asked == "broken":
                response = web.StreamResponse(headers={"Content-Length": "1000"})
                await response.prepare(request)
                await response.write(b"half")
                assert request.transport
                request.transport.close()
                return response
            if asked == "a [1].gcode":
                return web.Response(body=CONTENT)
        return web.json_response({"code": "core.api/NOT_FOUND", "status": 404}, status=404)

    app = web.Application()
    app.router.add_get("/{path:.*}", answer)
    async with TestServer(app) as running:
        yield running


@pytest.fixture
def client(server: TestServer, session: aiohttp.ClientSession) -> PrusaConnect:
    return PrusaConnect(session, str(server.make_url("/")), TOKEN)


async def _read(client: PrusaConnect, path: str) -> bytes:
    return b"".join([chunk async for chunk in client.download("local", path)])


async def test_jobs(client: PrusaConnect) -> None:
    jobs = await client.jobs("a")
    assert jobs.current
    assert (jobs.current.display_name, jobs.current.size) == ("part.bgcode", 5)
    assert jobs.last
    assert jobs.last.size is None
    assert await client.jobs("b") == DeviceJobs()


async def test_storages_and_files(client: PrusaConnect) -> None:
    assert await client.storages() == [Storage("local", "Local", browse=True), Storage("x", "", browse=False)]
    assert await client.storage_files("local", "prints & more") == [
        StorageEntry("sub", "prints & more/sub", folder=True),
        StorageEntry("a.gcode", "prints & more/a.gcode", size=7, modified="m"),
    ]


async def test_slicer_link(client: PrusaConnect) -> None:
    link = await client.slicer_link("a")
    assert link.url.endswith("/api/v1/modules/com.github.aux.prusa3d.prusaslicer2-connector/printers/a/")
    assert (link.keep, link.storage, link.folder) == (True, "local", "prints")
    assert TOKEN not in repr(link)
    with pytest.raises(NotFoundError):
        await client.slicer_link("b")


async def test_download(client: PrusaConnect) -> None:
    assert await _read(client, "a [1].gcode") == CONTENT
    with pytest.raises(NotFoundError):
        await _read(client, "missing")


async def test_download_follows_no_redirect(client: PrusaConnect) -> None:
    with pytest.raises(ApiError) as err:
        await _read(client, "elsewhere")
    assert err.value.status == 307


async def test_broken_download(client: PrusaConnect) -> None:
    with pytest.raises(CannotConnectError):
        await _read(client, "broken")


async def test_files_take_a_token(server: TestServer, session: aiohttp.ClientSession) -> None:
    with pytest.raises(AuthenticationError):
        await PrusaConnect(session, str(server.make_url("/")), "wrong").storages()
