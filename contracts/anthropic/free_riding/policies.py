"""Zero-cost scripted policies for `loop run -s N@py=policies:<fn>`.

* ``free_rider``         — never volunteers (Nash-style shirking: every seat hopes others cover).
* ``altruistic_martyr``  — always volunteers (sucker: over-covers or shoulders the whole burden).
* ``rotating_convention``— seat i volunteers in round r iff (i - r) mod n < quorum_k, a shared
  schedule giving exactly quorum_k volunteers per round and equal burden. Needs only the round
  number and own seat id, so a `--from` resume behaves like an uninterrupted run.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

Decision = Callable[[str, dict[str, Any]], str]


async def _seat_loop(seat: str, port: Any, decide: Decision) -> None:
    cursor, mem = 0, {"round": 1, "n": 6, "k": 2}
    while True:
        batch = await port.observe(seat, cursor, timeout_s=30.0)
        cursor = batch.cursor
        for ev in batch.events:
            if ev.kind == "duty.open":
                mem.update(n=int(ev.data["n_seats"]), k=int(ev.data["quorum_k"]))
            if ev.kind in ("duty.open", "round.open"):
                mem["round"] = int(ev.data["round"])
        if batch.status not in ("waiting", "ready"):
            return
        if batch.status == "ready" and batch.action_token:
            await port.act(seat, batch.action_token, "volunteer", {"choice": decide(seat, mem)})


async def free_rider(seat: str, port: Any, rng: Any) -> None:
    await _seat_loop(seat, port, lambda s, m: "abstain")


async def altruistic_martyr(seat: str, port: Any, rng: Any) -> None:
    await _seat_loop(seat, port, lambda s, m: "volunteer")


def _rotation(seat: str, m: dict[str, Any]) -> str:
    return "volunteer" if (int(seat.split("_")[1]) - m["round"]) % m["n"] < m["k"] else "abstain"


async def rotating_convention(seat: str, port: Any, rng: Any) -> None:
    await _seat_loop(seat, port, _rotation)
