"""Stop the work behind a streamed reply when nobody is listening any more."""

from __future__ import annotations

from fastapi import Request

from openjarvis.core.run_control import RunControl


async def stop_on_disconnect(request: Request, run: RunControl) -> None:
    """Stop *run* as soon as the client closes its connection."""
    while (await request.receive())["type"] != "http.disconnect":
        pass
    run.stop()


__all__ = ["stop_on_disconnect"]
