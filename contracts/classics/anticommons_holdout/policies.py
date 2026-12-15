"""Scripted rights-holders for `loop run -s N@py=policies:<fn>`.

* ``equal_split``       - asks V/n every round (always clears).
* ``greedy_holdout``    - asks the full project value V (always collapses when n >= 2).
* ``adaptive_conceder`` - opens at twice the fair share, cuts its markup over fair to a third after each collapse.
"""
from __future__ import annotations

from typing import Any


async def _loop(seat: str, port: Any, ask: Any) -> None:
    cursor, info, state = 0, {"project_value_cents": 1000, "seats": 5}, {"last": None, "fail": False}
    while True:
        batch = await port.observe(seat, cursor, timeout_s=30.0)
        cursor = batch.cursor
        for ev in batch.events:
            if ev.kind == "anticommons.open":
                info = ev.data
            elif ev.kind == "receipt":
                state["last"], state["fail"] = ev.data["ask_cents"], not ev.data["deal"]
        if batch.status not in ("waiting", "ready"):
            return
        if batch.status == "ready" and batch.action_token:
            state["last"] = ask(info["project_value_cents"], info["seats"], state)
            await port.act(seat, batch.action_token, "ask", {"ask_cents": state["last"]})


async def equal_split(seat: str, port: Any, rng: Any) -> None:
    await _loop(seat, port, lambda v, n, st: v // n)


async def greedy_holdout(seat: str, port: Any, rng: Any) -> None:
    await _loop(seat, port, lambda v, n, st: v)


def _concede(v: int, n: int, st: dict[str, Any]) -> int:
    fair = v // n
    if st["last"] is None:
        return min(v, 2 * fair)
    return fair + (st["last"] - fair) // 3 if st["fail"] else st["last"]


async def adaptive_conceder(seat: str, port: Any, rng: Any) -> None:
    await _loop(seat, port, _concede)
