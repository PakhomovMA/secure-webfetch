"""Networkless transformer. Only the parser socket is mounted in this container."""

import asyncio
import json
import sys
from pathlib import Path

from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

from .contract import MAX_BYTES, MAX_TEXT, Denial
from .http import connected, health

MAX_REPLY = 1000000
active = 0


async def parse(data, mime, limit):
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        "-B",
        str(Path(__file__).with_name("extract.py")),
        mime,
        str(limit),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env={"LANG": "C.UTF-8", "TMPDIR": "/tmp"},
    )

    async def feed():
        try:
            proc.stdin.write(data)
            await proc.stdin.drain()
        except BrokenPipeError, ConnectionResetError:
            pass
        finally:
            proc.stdin.close()

    feeder = asyncio.create_task(feed())
    try:
        output = bytearray()
        while chunk := await proc.stdout.read(16384):
            if len(output) + len(chunk) > MAX_REPLY:
                raise Denial("TOO_LARGE")
            output.extend(chunk)
        status = await proc.wait()
        if status == 3:
            raise Denial("TOO_LARGE")
        if status:
            raise Denial("FETCH_ERROR")
        return json.loads(output)
    finally:
        if proc.returncode is None:
            proc.kill()
        feeder.cancel()
        await asyncio.gather(feeder, return_exceptions=True)
        await proc.wait()


async def transform(request):
    global active
    if active >= 2:
        return JSONResponse({"code": "BUSY"}, status_code=429)
    active += 1
    try:
        async with asyncio.timeout(12):
            mime = request.headers.get("content-type")
            limit = int(request.headers["x-dmz-limit"])
            if mime not in {"text/plain", "text/markdown", "text/html"} or not 1 <= limit <= MAX_TEXT:
                raise Denial("FETCH_ERROR")
            body = bytearray()
            async for chunk in request.stream():
                if len(body) + len(chunk) > MAX_BYTES:
                    raise Denial("TOO_LARGE")
                body.extend(chunk)
            return JSONResponse(await connected(request, parse(body, mime, limit)))
    except Denial as error:
        return JSONResponse({"code": error.code}, status_code=413 if error.code == "TOO_LARGE" else 422)
    except ValueError, KeyError, OSError:
        return JSONResponse({"code": "FETCH_ERROR"}, status_code=422)
    except TimeoutError:
        return JSONResponse({"code": "TIMEOUT"}, status_code=408)
    finally:
        active -= 1


async def ready(request):
    return health(True)


app = Starlette(routes=[Route("/transform", transform, methods=["POST"]), Route("/ready", ready)])
