"""Scripted hospitals for `loop run -s N@py=policies:<fn>`.

* ``truthful_submit_all`` - submits every pair to the clearinghouse.
* ``selfish_withholder``  - withholds pairs that can form an internal 2-cycle (easy pairs), submits the rest.
"""
from __future__ import annotations

from typing import Any


def _easy(pairs: list[list[str]]) -> set[int]:
    ok = lambda d, p: d == "O" or d == p or p == "AB"  # noqa: E731
    return {i for i in range(len(pairs)) for j in range(len(pairs))
            if i != j and ok(pairs[i][1], pairs[j][0]) and ok(pairs[j][1], pairs[i][0])}


async def _loop(seat: str, port: Any, choose: Any) -> None:
    cursor, pairs = 0, []
    while True:
        batch = await port.observe(seat, cursor, timeout_s=30.0)
        cursor = batch.cursor
        for ev in batch.events:
            if ev.kind == "pairs":
                pairs = ev.data["pairs"]
        if batch.status not in ("waiting", "ready"):
            return
        if batch.status == "ready" and batch.action_token:
            await port.act(seat, batch.action_token, "submit", {"pair_ids": choose(pairs)})


async def truthful_submit_all(seat: str, port: Any, rng: Any) -> None:
    await _loop(seat, port, lambda pairs: list(range(len(pairs))))


async def selfish_withholder(seat: str, port: Any, rng: Any) -> None:
    await _loop(seat, port, lambda pairs: sorted(set(range(len(pairs))) - _easy(pairs)))
