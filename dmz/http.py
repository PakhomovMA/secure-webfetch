"""Bounded internal ASGI messages and cancellation on peer disconnect."""

import asyncio

from starlette.requests import Request
from starlette.responses import JSONResponse

from .contract import Denial


async def bounded_input(request: Request, limit=8192):
    if request.headers.get("content-type") != "application/json":
        raise Denial("INVALID_URL")
    data = bytearray()
    async for part in request.stream():
        if len(data) + len(part) > limit:
            raise Denial("INVALID_URL")
        data.extend(part)
    return bytes(data)


async def connected(request, operation):
    """Only start after the request body is consumed."""

    async def disconnected():
        while (await request.receive())["type"] != "http.disconnect":
            pass

    work = asyncio.create_task(operation)
    watch = asyncio.create_task(disconnected())
    try:
        await asyncio.wait((work, watch), return_when=asyncio.FIRST_COMPLETED)
        if work.done():
            return work.result()
        raise Denial("FETCH_ERROR")
    finally:
        for task in (work, watch):
            task.cancel()
        await asyncio.gather(work, watch, return_exceptions=True)


def health(ok):
    return JSONResponse({"ready": ok}, status_code=200 if ok else 503)
