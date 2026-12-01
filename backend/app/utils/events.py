"""Execution events streamed to the UI. Same `id` = update of an existing step."""
from __future__ import annotations

from typing import Any, Awaitable, Callable, Optional

from ..schemas.extraction import now_iso

Emit = Callable[[dict], Awaitable[None]]


async def noop_emit(_: dict) -> None:
    return None


async def step(emit: Optional[Emit], id: str, agent: str, message: str, status: str = "running",
               detail: Optional[str] = None, progress: Optional[tuple[int, int]] = None, tool: Optional[str] = None) -> None:
    if emit is None:
        return
    ev: dict[str, Any] = {"event": "step", "id": id, "agent": agent, "message": message, "status": status, "ts": now_iso()}
    if detail:
        ev["detail"] = detail
    if tool:
        ev["tool"] = tool
    if progress:
        ev["progress"] = {"done": progress[0], "total": progress[1]}
    await emit(ev)
