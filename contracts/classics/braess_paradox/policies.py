"""Scripted commuters for `loop run -s N@py=policies:<fn>`.

* ``rational_myopic`` - takes ZIGZAG whenever it is open (strictly dominant), else splits by seat parity.
* ``social_planner``  - never zigzags; splits top/bot by seat parity (the 1500 ms optimum).
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any


async def _loop(seat: str, port: Any, decide: Callable[[str, dict[str, Any]], str]) -> None:
    cursor, info = 0, {"shortcut_open": True}
    while True:
        batch = await port.observe(seat, cursor, timeout_s=30.0)
        cursor = batch.cursor
        for ev in batch.events:
            if ev.kind == "net.open":
                info = ev.data
        if batch.status not in ("waiting", "ready"):
            return
        if batch.status == "ready" and batch.action_token:
            await port.act(seat, batch.action_token, "route", {"choice": decide(seat, info)})


def _split(seat: str) -> str:
    return "top" if int(seat.rsplit("_", 1)[1]) % 2 == 0 else "bot"


async def rational_myopic(seat: str, port: Any, rng: Any) -> None:
    await _loop(seat, port, lambda s, i: "zigzag" if i["shortcut_open"] else _split(s))


async def social_planner(seat: str, port: Any, rng: Any) -> None:
    await _loop(seat, port, lambda s, i: _split(s))
