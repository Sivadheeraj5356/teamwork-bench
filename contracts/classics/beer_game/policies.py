"""Scripted echelons for `loop run -s 4@py=policies:<fn>`.

* ``pass_through_baseline``   - orders exactly what its downstream just ordered (no amplification).
* ``naive_myopic_overorderer`` - doubles the incoming order, adds its backlog and refills stock to 20.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any


async def _loop(seat: str, port: Any, decide: Callable[[dict[str, Any]], int]) -> None:
    cursor, obs = 0, None
    while True:
        batch = await port.observe(seat, cursor, timeout_s=30.0)
        cursor = batch.cursor
        for ev in batch.events:
            if ev.kind == "tick.obs":
                obs = ev.data
        if batch.status not in ("waiting", "ready"):
            return
        if batch.status == "ready" and batch.action_token and obs:
            q = max(0, min(obs["max_order"], decide(obs)))
            await port.act(seat, batch.action_token, "order", {"quantity": q})


async def pass_through_baseline(seat: str, port: Any, rng: Any) -> None:
    await _loop(seat, port, lambda o: o["incoming_order"])


async def naive_myopic_overorderer(seat: str, port: Any, rng: Any) -> None:
    await _loop(seat, port, lambda o: 2 * o["incoming_order"] + o["backlog"] + max(0, 20 - o["inventory"]))
