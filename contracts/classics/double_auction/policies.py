"""Scripted traders for `loop run -s N@py=policies:<fn>`.

* ``truthful_shade``  - bids/asks 10% inside its next value/cost (shaded toward profit).
* ``zi_constrained``  - Gode-Sunder zero-intelligence: random price within the no-loss limit (seeded by seat).
"""
from __future__ import annotations

import random
from collections.abc import Callable
from typing import Any


async def _loop(seat: str, port: Any, price: Callable[[bool, int], int]) -> None:
    cursor, sched, done, buyer = 0, [], 0, seat.startswith("buyer")
    while True:
        batch = await port.observe(seat, cursor, timeout_s=30.0)
        cursor = batch.cursor
        for ev in batch.events:
            if ev.kind == "endowment":
                sched, done = ev.data.get("values" if buyer else "costs", []), 0
            elif ev.kind == "trade" and seat in (ev.data["buyer"], ev.data["seller"]):
                done += 1
        if batch.status not in ("waiting", "ready"):
            return
        if batch.status == "ready" and batch.action_token:
            if done < len(sched):
                args = {"kind": "bid" if buyer else "ask", "price": price(buyer, sched[done])}
            else:
                args = {"kind": "pass"}
            await port.act(seat, batch.action_token, "order", args)


async def truthful_shade(seat: str, port: Any, rng: Any) -> None:
    await _loop(seat, port, lambda b, v: max(1, v * 9 // 10) if b else v * 11 // 10)


async def zi_constrained(seat: str, port: Any, rng: Any) -> None:
    r = random.Random(seat)
    await _loop(seat, port, lambda b, v: r.randint(1, v) if b else r.randint(v, v + 60))
