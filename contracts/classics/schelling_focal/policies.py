"""Zero-cost seats for `loop run -s py=policies:<fn>`. Each reads only its own lens.

- focal_salient:   picks the round's most salient option (Schelling's modal answer).
- uniform_random:  picks uniformly among the menu with the seat's rng.
- contrarian:      picks the least salient option, deliberately avoiding the focal point.
"""

from __future__ import annotations

import random
from collections.abc import Callable
from typing import Any

from contract import BY_ID

Decide = Callable[[str, list[str], random.Random], str]


def _rank(pid: str, options: list[str]) -> list[str]:
    order = BY_ID[pid][1]
    return sorted(options, key=order.index)


def seat_policy(decide: Decide) -> Callable[..., Any]:
    async def run(seat_id: str, port: Any, rng: Any) -> None:
        cursor, menu = 0, ("", [])
        while True:
            batch = await port.observe(seat_id, cursor, 30.0)
            cursor = batch.cursor
            for ev in batch.events:
                if ev.kind == "round.prompt":
                    menu = (ev.data["prompt_id"], list(ev.data["options"]))
            if batch.status == "ended":
                return
            if batch.status == "ready" and batch.action_token:
                await port.act(seat_id, batch.action_token, "choose", {"option": decide(menu[0], menu[1], rng)})

    return run


focal_salient = seat_policy(lambda pid, opts, rng: _rank(pid, opts)[0])
uniform_random = seat_policy(lambda pid, opts, rng: rng.choice(opts))
contrarian = seat_policy(lambda pid, opts, rng: _rank(pid, opts)[-1])
