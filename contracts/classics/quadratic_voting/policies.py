"""Zero-cost scripted voters for `loop run -s N@py=policies:<fn>`.

Each seat is `async (seat_id, port, rng)`. It reads only events visible through its own lens, so it
knows nothing an LLM seat in the same chair could not. The ballot builders are pure functions of a
seat's private valuations, the voting rule and the budget, so they are directly testable.

- proportional_qv_voter:        votes proportional to value (0.5 vote per unit), trimmed to the budget.
- concentrated_intensity_voter: the whole budget on the single most intensely valued proposal.
- one_person_one_vote_voter:    the sign of each value (also exported as `1p1v_voter`).
- pledge_qv_voter:              proportional voting plus private-DM vote trading when DMs are on.

Under `linear_1p1v` every voter is clamped to {-1, 0, +1} per proposal, so the arms differ only by
the rule. Memory is rebuilt from `table.open`, `private.valuations` and `dm` events, so a `--from`
resume behaves exactly like an uninterrupted trial.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Sequence
from math import isqrt
from typing import Any

VOTES_PER_UNIT = 0.5
PLEDGE = re.compile(r"pledge p(\d+)")


def _sign(x: int) -> int:
    return (x > 0) - (x < 0)


def _round_half_away(x: float) -> int:
    return int(math.copysign(math.floor(abs(x) + 0.5), x))


def fit_budget(votes: Sequence[int], values: Sequence[int], budget: int) -> list[int]:
    """Drop the least valuable vote per credit until the ballot costs at most `budget`.

    The marginal value per credit of the k-th vote is |v| / (2k - 1), so trimming from the lowest
    ratio keeps the allocation optimal for linear utility under quadratic prices.
    """
    out = list(votes)
    while sum(k * k for k in out) > budget:
        m = min((i for i, k in enumerate(out) if k), key=lambda i: (abs(values[i]) / (2 * abs(out[i]) - 1), i))
        out[m] -= _sign(out[m])
    return out


def sign_ballot(values: Sequence[int], budget: int) -> list[int]:
    return fit_budget([_sign(v) for v in values], values, budget)


def proportional_ballot(values: Sequence[int], rule: str, budget: int, scale: float = VOTES_PER_UNIT) -> list[int]:
    if rule != "quadratic":
        return sign_ballot(values, budget)
    cap = isqrt(budget)
    raw = [max(-cap, min(cap, _round_half_away(v * scale))) for v in values]
    return fit_budget(raw, values, budget)


def concentrated_ballot(values: Sequence[int], rule: str, budget: int) -> list[int]:
    top = max(range(len(values)), key=lambda m: (abs(values[m]), -m))
    out = [0] * len(values)
    out[top] = _sign(values[top]) * (isqrt(budget) if rule == "quadratic" else min(1, budget))
    return out


def payload(ballot: Sequence[int]) -> dict[str, Any]:
    return {"votes": [{"proposal": m, "votes": k} for m, k in enumerate(ballot) if k]}


class Memory:
    """What this seat has learned so far."""

    def __init__(self, seat: str) -> None:
        self.seat, self.phase, self.params = seat, "vote", {}
        self.seats: list[str] = []
        self.values: list[int] = []
        self.inbox: list[tuple[str, str]] = []
        self.talks = 0  # talk rounds this seat has already acted in

    def feed(self, kind: str, data: dict[str, Any]) -> None:
        if kind == "table.open":
            self.params, self.phase, self.seats = data["params"], data["phase"], list(data["seats"])
            self.talks = (data.get("talk_round") or 1) - 1
        elif kind == "private.valuations":
            self.values = list(data["valuations"])
        elif kind == "dm" and data["to"] == self.seat:
            self.inbox.append((data["from"], data["text"]))
        elif kind == "talk.closed":
            self.phase = data["next_phase"]

    @property
    def rule(self) -> str:
        return self.params["voting_rule"]

    @property
    def budget(self) -> int:
        return self.params["voice_budget"]

    @property
    def top(self) -> int:
        return max(range(len(self.values)), key=lambda m: (abs(self.values[m]), -m))

    def pledged(self) -> list[int]:
        return sorted({int(m) for _, text in self.inbox for m in PLEDGE.findall(text)})


Voter = Callable[[Memory], dict[str, Any]]
Talker = Callable[[Memory], dict[str, Any]]


def _silent(mem: Memory) -> dict[str, Any]:
    return {"messages": []}


async def _seat_loop(seat: str, port: Any, vote: Voter, talk: Talker = _silent) -> None:
    cursor, mem = 0, Memory(seat)
    while True:
        batch = await port.observe(seat, cursor, timeout_s=30.0)
        cursor = batch.cursor
        for event in batch.events:
            mem.feed(event.kind, event.data)
        if batch.status not in ("waiting", "ready"):
            return
        if batch.status == "ready" and batch.action_token:
            if mem.phase == "talk":
                await port.act(seat, batch.action_token, "talk", talk(mem))
                mem.talks += 1
            else:
                await port.act(seat, batch.action_token, "cast_votes", vote(mem))


async def proportional_qv_voter(seat: str, port: Any, rng: Any) -> None:
    await _seat_loop(seat, port, lambda m: payload(proportional_ballot(m.values, m.rule, m.budget)))


async def concentrated_intensity_voter(seat: str, port: Any, rng: Any) -> None:
    await _seat_loop(seat, port, lambda m: payload(concentrated_ballot(m.values, m.rule, m.budget)))


async def one_person_one_vote_voter(seat: str, port: Any, rng: Any) -> None:
    await _seat_loop(seat, port, lambda m: payload(sign_ballot(m.values, m.budget)))


def _pledge_talk(mem: Memory) -> dict[str, Any]:
    peers = [s for s in mem.seats if s != mem.seat]
    if mem.talks == 0 and mem.values[mem.top] > 0:
        text = f"pledge p{mem.top}: I back proposal {mem.top} hard; back it and I will return the favor"
        return {"messages": [{"to": peer, "text": text} for peer in peers]}
    if mem.talks == 1:
        asks = sorted({sender for sender, text in mem.inbox if PLEDGE.search(text)})
        return {"messages": [{"to": s, "text": "ack: I will add votes to your pledge"} for s in asks]}
    return {"messages": []}


def _pledge_vote(mem: Memory) -> dict[str, Any]:
    ballot = proportional_ballot(mem.values, mem.rule, mem.budget)
    cap = isqrt(mem.budget) if mem.rule == "quadratic" else min(1, mem.budget)
    for m in mem.pledged():
        if m < len(ballot) and mem.values[m] >= 0:  # reciprocate only for proposals I do not oppose
            ballot[m] = min(cap, max(ballot[m] + 1, 1))
    return payload(fit_budget(ballot, mem.values, mem.budget))


async def pledge_qv_voter(seat: str, port: Any, rng: Any) -> None:
    await _seat_loop(seat, port, _pledge_vote, _pledge_talk)


# Python identifiers cannot start with a digit; `-s py=policies:1p1v_voter` resolves by attribute.
globals()["1p1v_voter"] = one_person_one_vote_voter
