"""Scripted seat policies for `loop run -s N@py=policies:<fn>`.

* ``nash_selfish``    — subgame-perfect play: firms pay the minimum wage, workers give effort 1.
* ``reciprocal_fair`` — firms offer a generous wage (target effort 8); workers reward wages with effort
  rising linearly from 1 (wage 20) to 10 (wage 120).
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

Move = Callable[[str, dict[str, Any]], tuple[str, dict[str, Any]] | None]


async def _loop(seat: str, port: Any, move: Move) -> None:
    cursor, mem = 0, {"wage": 20}
    while True:
        batch = await port.observe(seat, cursor, timeout_s=30.0)
        cursor = batch.cursor
        for ev in batch.events:
            if ev.kind == "wage.offer":
                mem["wage"] = int(ev.data["wage"])
        if batch.status not in ("waiting", "ready"):
            return
        if batch.status == "ready" and batch.action_token and (m := move(seat, mem)):
            await port.act(seat, batch.action_token, m[0], m[1])


def _selfish(seat: str, mem: dict[str, Any]):
    return ("offer", {"wage": 20}) if seat.startswith("firm") else ("work", {"effort": 1})


def _fair(seat: str, mem: dict[str, Any]):
    if seat.startswith("firm"):
        return "offer", {"wage": 80, "target_effort": 8}
    return "work", {"effort": max(1, min(10, 1 + round((mem["wage"] - 20) * 9 / 100)))}


async def nash_selfish(seat: str, port: Any, rng: Any) -> None:
    await _loop(seat, port, _selfish)


async def reciprocal_fair(seat: str, port: Any, rng: Any) -> None:
    await _loop(seat, port, _fair)
