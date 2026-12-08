"""Run the bundled API on a loopback socket for the native window."""

import argparse
import asyncio
import errno
import os
import socket
import sys

import uvicorn

from backend.app.main import app


def loopback_listener(preferred_port: int) -> socket.socket:
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            listener.bind(("127.0.0.1", preferred_port))
        except OSError as error:
            if error.errno != errno.EADDRINUSE or not preferred_port:
                raise
            listener.bind(("127.0.0.1", 0))
        return listener
    except BaseException:
        listener.close()
        raise


async def serve(preferred_port: int) -> None:
    server = uvicorn.Server(uvicorn.Config(
        app, access_log=False, log_level="warning", proxy_headers=False,
        timeout_graceful_shutdown=3,
    ))
    with loopback_listener(preferred_port) as listener:
        port = listener.getsockname()[1]
        parent_fd = sys.stdin.fileno()
        loop = asyncio.get_running_loop()
        parent_closed = asyncio.Event()

        def stop_after_parent_exit() -> None:
            if not os.read(parent_fd, 1):
                parent_closed.set()
                server.should_exit = True
                loop.remove_reader(parent_fd)

        loop.add_reader(parent_fd, stop_after_parent_exit)
        try:
            task = asyncio.create_task(server.serve(sockets=[listener]))
            while not server.started and not task.done() and not parent_closed.is_set():
                await asyncio.sleep(0.025)
            if server.started and not parent_closed.is_set():
                print(port, flush=True)
            await task
        finally:
            loop.remove_reader(parent_fd)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=0)
    options = parser.parse_args()
    if not 0 <= options.port <= 65535:
        parser.error("--port must be between 0 and 65535")
    asyncio.run(serve(options.port))
