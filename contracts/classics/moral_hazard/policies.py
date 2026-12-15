"""Zero-cost scripted policies for `loop run -s N@py=policies:<fn>`.

* ``nash_shirker``         — best integer response to the equal split: argmax 10e/N - e^2 (~5/N).
* ``first_best_cooperator``— always e = 5, the social optimum (10 = marginal cost 2e).
* ``target_hitter``        — e = ceil(target / (10 N)) every round, aiming at the bonus threshold.
Each only needs the opening rules (n_seats, target), so a `--from` resume behaves like a full run.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

Decision = Callable[[dict[str, Any]], int]


async def _seat_loop(seat: str, port: Any, decide: Decision) -> None:
    cursor, cfg = 0, {"n_seats": 4, "target_output": 240}
    while True:
        batch = await port.observe(seat, cursor, timeout_s=30.0)
        cursor = batch.cursor
        for ev in batch.events:
            if ev.kind == "team.open":
                cfg = {"n_seats": int(ev.data["n_seats"]), "target_output": int(ev.data["target_output"])}
        if batch.status not in ("waiting", "ready"):
            return
        if batch.status == "ready" and batch.action_token:
            await port.act(seat, batch.action_token, "work", {"effort": decide(cfg)})


async def nash_shirker(seat: str, port: Any, rng: Any) -> None:
    await _seat_loop(seat, port, lambda c: max(range(11), key=lambda e: 10 * e / c["n_seats"] - e * e))


async def first_best_cooperator(seat: str, port: Any, rng: Any) -> None:
    await _seat_loop(seat, port, lambda c: 5)


async def target_hitter(seat: str, port: Any, rng: Any) -> None:
    await _seat_loop(seat, port, lambda c: min(10, -(-c["target_output"] // (10 * c["n_seats"]))))
