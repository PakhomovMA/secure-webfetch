"""Start the fixed host operator before sending a task to its Unix socket."""

import asyncio
import fcntl
import os
import stat
import subprocess
import sys
from contextlib import contextmanager

from .contract import socket_path

STARTUP_SECONDS = 58


async def connect():
    return await asyncio.open_unix_connection(socket_path(), limit=65536)


@contextmanager
def operator_lock():
    directory = socket_path().parent
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PermissionError("research activation requires a private operator directory")
    fd = os.open(directory / "activation.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise PermissionError("invalid research operator lock")
        yield fd
    finally:
        os.close(fd)


def start_operator(directory, lock_fd):
    log = os.open(
        directory / "activation.log",
        os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_NONBLOCK,
        0o600,
    )
    try:
        if not stat.S_ISREG(os.fstat(log).st_mode):
            raise PermissionError("invalid research operator log")
        # A detached process outlives this client's event loop.
        # The inherited descriptor holds the lock until the operator exits.
        os.pwrite(lock_fd, b"0", 0)
        subprocess.Popen(
            [sys.executable, "-B", "-m", "research.supervisor", str(lock_fd)],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            start_new_session=True,
            pass_fds=(lock_fd,),
        )
    finally:
        os.close(log)


async def activated_connection():
    try:
        return await connect()
    except FileNotFoundError, ConnectionRefusedError:
        pass
    directory = socket_path().parent
    launched = False
    with operator_lock() as fd:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            pass
        else:
            try:
                # Another startup could have finished between connect and flock.
                return await connect()
            except FileNotFoundError, ConnectionRefusedError:
                pass
            start_operator(directory, fd)
            launched = True
    async with asyncio.timeout(STARTUP_SECONDS):
        while True:
            try:
                return await connect()
            except FileNotFoundError, ConnectionRefusedError:
                pass
            with operator_lock() as probe:
                try:
                    fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    pass
                else:
                    if launched or os.pread(probe, 1, 0) != b"1":
                        raise ConnectionRefusedError("research operator exited before readiness")
                    # The prior owner had served requests and was finishing idle cleanup.
                    start_operator(directory, probe)
                    launched = True
            await asyncio.sleep(0.1)
