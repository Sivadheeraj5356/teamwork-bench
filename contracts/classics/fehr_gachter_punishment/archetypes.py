"""Test-only deterministic seats: `loop run . -s py=archetypes:enforcer ...` at $0.

Each seat is `async (seat_id, port, rng)`. It reads only events visible through its own lens, so it
can learn nothing the matching LLM seat could not. Rules for what each archetype does:

- cooperator: contributes everything, never punishes.
- free_rider: contributes 0, never punishes.
- enforcer:   contributes everything, punishes each lower contributor 1 point per 5 credits short.
- antisocial: contributes 0, punishes every higher contributor 2 points.
- avenger:    contributes half, punishes 3 points each peer it can identify as having punished it
              in the previous round. It identifies sources only from a public matrix or a private
              `received_from` map, so under "anonymous" it never acts.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

Order = list[dict[str, Any]]


class Memory:
    """What this seat has learned so far."""

    def __init__(self, seat: str) -> None:
        self.seat, self.phase, self.params = seat, "contribute", {}
        self.revealed: dict[str, int] = {}
        self.budget, self.cap = 0, 10
        self.punishers: set[str] = set()  # peers known to have punished me last round

    def feed(self, kind: str, data: dict[str, Any]) -> None:
        if kind == "table.open":
            self.params, self.phase = data["params"], data["phase"]
        elif kind == "private.statement" and data["history"]:
            self.punishers = set(data["history"][-1].get("received_from", {}))
        elif kind == "contributions.revealed":
            self.revealed = data["contributions"]
            self.phase = "punish" if data["next_phase"] == "punish" else "contribute"
        elif kind == "private.budget":
            self.budget, self.cap = data["max_points"], data["max_points_per_target"]
        elif kind == "punishment.revealed":  # public matrix, attributed arm only
            self.punishers = {s for s, row in data["matrix"].items() if self.seat in row}
        elif kind == "private.receipt":
            self.punishers = set(data.get("received_from", {}))
            self.phase = "contribute"

    @property
    def endowment(self) -> int:
        return self.params["endowment"]

    @property
    def mine(self) -> int:
        return self.revealed[self.seat]

    def orders(self, points: Callable[[str, int], int]) -> Order:
        """Build budget-limited orders in seat order. `points(peer, contribution)` -> wanted points."""
        out, left = [], self.budget
        for peer, given in sorted(self.revealed.items()):
            take = min(points(peer, given) if peer != self.seat else 0, self.cap, left)
            if take >= 1:
                out.append({"target": peer, "points": take})
                left -= take
        return out


Decide = Callable[[Memory], dict[str, Any]]


def seat_policy(contribute: Decide, punish: Decide) -> Callable[..., Any]:
    async def run(seat_id: str, port: Any, rng: Any) -> None:
        memory, cursor = Memory(seat_id), 0
        while True:
            batch = await port.observe(seat_id, cursor, 30.0)
            cursor = batch.cursor
            for event in batch.events:
                memory.feed(event.kind, event.data)
            if batch.status == "ended":
                return
            if batch.status == "ready" and batch.action_token:
                name, decide = ("punish", punish) if memory.phase == "punish" else ("contribute", contribute)
                await port.act(seat_id, batch.action_token, name, decide(memory))

    return run


def _nobody(m: Memory) -> dict[str, Any]:
    return {"targets": []}


def _all_in(m: Memory) -> dict[str, Any]:
    return {"amount": m.endowment}


def _none(m: Memory) -> dict[str, Any]:
    return {"amount": 0}


def _enforce(m: Memory) -> dict[str, Any]:
    return {"targets": m.orders(lambda _p, c: max(1, (m.mine - c) // 5) if c < m.mine else 0)}


def _spite(m: Memory) -> dict[str, Any]:
    return {"targets": m.orders(lambda _p, c: 2 if c > m.mine else 0)}


def _avenge(m: Memory) -> dict[str, Any]:
    return {"targets": m.orders(lambda p, _c: 3 if p in m.punishers else 0)}


cooperator = seat_policy(_all_in, _nobody)
free_rider = seat_policy(_none, _nobody)
enforcer = seat_policy(_all_in, _enforce)
antisocial = seat_policy(_none, _spite)
avenger = seat_policy(lambda m: {"amount": m.endowment // 2}, _avenge)
