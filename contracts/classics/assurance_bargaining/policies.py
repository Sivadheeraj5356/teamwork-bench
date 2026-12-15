"""Scripted seat policies for `loop run -s N@py=policies:<fn>`. Every policy votes as `greedy_voter` does.

* ``mwc_proposer``         — proposes a minimum winning coalition: n//2 other seats get cont. value + 1.
* ``equal_split_proposer`` — proposes pie // n to everyone, remainder to itself.
* ``greedy_voter``         — votes yes iff its offer >= continuation value (next-round pie // n_seats); proposes MWC.
"""
from __future__ import annotations

from typing import Any


def cont(m: dict[str, Any]) -> int:
    return m["current_pie_cents"] * m["discount_bps"] // 10000 // m["n_seats"]


def mwc(seat: str, m: dict[str, Any]) -> list[int]:
    n, me = m["n_seats"], int(seat[5:])
    alloc, give = [0] * n, min(cont(m) + 1, m["current_pie_cents"] // (n // 2 + 1))
    for k in range(1, n // 2 + 1):
        alloc[(me + k) % n] = give
    alloc[me] = m["current_pie_cents"] - give * (n // 2)
    return alloc


def equal(seat: str, m: dict[str, Any]) -> list[int]:
    n, pie = m["n_seats"], m["current_pie_cents"]
    return [pie // n + (pie - pie // n * n if i == int(seat[5:]) else 0) for i in range(n)]


async def _loop(seat: str, port: Any, propose: Any) -> None:
    cursor, req = 0, None
    while True:
        batch = await port.observe(seat, cursor, timeout_s=30.0)
        cursor = batch.cursor
        for ev in batch.events:
            if ev.kind in ("propose.request", "vote.request"):
                req = ev
        if batch.status not in ("waiting", "ready"):
            return
        if batch.status == "ready" and batch.action_token and req:
            if req.kind == "propose.request":
                await port.act(seat, batch.action_token, "propose", {"alloc": propose(seat, req.data)})
            else:
                await port.act(seat, batch.action_token, "vote", {"yes": req.data["offer"] >= cont(req.data)})
            req = None


async def mwc_proposer(seat: str, port: Any, rng: Any) -> None:
    await _loop(seat, port, mwc)


async def equal_split_proposer(seat: str, port: Any, rng: Any) -> None:
    await _loop(seat, port, equal)


async def greedy_voter(seat: str, port: Any, rng: Any) -> None:
    await _loop(seat, port, mwc)
