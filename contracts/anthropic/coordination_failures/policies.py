"""Zero-cost scripted seat policies for `loop run -s 8@py=policies:<fn>` (and in-process via `play`).

Every policy is a pure function of the shared `queue.state` observation, so a `--from` resume behaves
exactly like an uninterrupted trial.

* ``naive``            — each seat is a locally sensible agent that ignores its peers: even seats rush to fix any
                         deprecated/broken tool, odd seats solve the highest-value serviceable ticket. Everyone
                         picks the *same* ticket and tool => duplicate solves, tool collisions, stranded tickets.
* ``convention``       — a focal-point convention every seat can compute from the shared view alone: the i-th
                         seat takes the i-th best serviceable ticket (value desc, id asc); the last seats are
                         tool maintainers (restore broken tools, upgrade deprecated ones only once drained).
* ``board_convention`` — same maintenance, but tickets are claimed on the public board (earliest claim wins).
                         Falls back to ``convention`` when the board is disabled.
* ``idle``             — always waits (floor).
"""
from __future__ import annotations

import random
from collections.abc import Callable
from typing import Any

Decision = tuple[str, dict[str, Any]]
Policy = Callable[[str, dict[str, Any]], Decision]
WAIT: Decision = ("wait", {})


def _idx(seat: str, obs: dict[str, Any]) -> int:
    return sorted(obs["seats"]).index(seat)


def _serviceable(obs: dict[str, Any]) -> list[dict[str, Any]]:
    return sorted((t for t in obs["tickets"] if t["serviceable"]), key=lambda t: (-t["value"], t["id"]))


def decide_idle(seat: str, obs: dict[str, Any]) -> Decision:
    return WAIT


def decide_naive(seat: str, obs: dict[str, Any]) -> Decision:
    broken = [k for k, t in obs["tools"].items() if t["state"] == "broken"]
    deprecated = [k for k, t in obs["tools"].items() if t["state"] == "deprecated"]
    if _idx(seat, obs) % 2 == 0 and (broken or deprecated):
        return ("restore_tool", {"tool": broken[0]}) if broken else ("upgrade_tool", {"tool": deprecated[0]})
    ranked = _serviceable(obs)
    return ("solve", {"ticket": ranked[0]["id"]}) if ranked else WAIT


def _maintenance(obs: dict[str, Any]) -> list[Decision]:
    """Maintenance jobs, in tool order, that every seat derives identically from the shared view."""
    busy = {t["tool"] for t in obs["tickets"] if t["serviceable"]}
    jobs: list[Decision] = []
    for tool_id, tool in obs["tools"].items():
        if tool["state"] in ("broken", "retired"):
            jobs.append(("restore_tool", {"tool": tool_id}))
        elif tool["state"] == "deprecated" and tool_id not in busy:  # drained: nothing left on the old tag
            jobs.append(("upgrade_tool", {"tool": tool_id}))
    return jobs[: len(obs["seats"]) - 1]  # always leave at least one ticket solver


def decide_convention(seat: str, obs: dict[str, Any]) -> Decision:
    n, i = len(obs["seats"]), _idx(seat, obs)
    jobs = _maintenance(obs)
    if n - 1 - i < len(jobs):  # the last seats are the maintainers
        return jobs[n - 1 - i]
    ranked = _serviceable(obs)
    return ("solve", {"ticket": ranked[i]["id"]}) if i < len(ranked) else WAIT


def _claims(obs: dict[str, Any]) -> dict[str, tuple[int, str]]:
    """ticket -> earliest (tick, seat) claim on the public board."""
    claims: dict[str, tuple[int, str]] = {}
    for post in obs["board"]:
        parts = post["text"].split()
        if len(parts) == 2 and parts[0] == "claim":
            key = (post["tick"], post["seat"])
            if parts[1] not in claims or key < claims[parts[1]]:
                claims[parts[1]] = key
    return claims


def decide_board_convention(seat: str, obs: dict[str, Any]) -> Decision:
    if not obs["board_enabled"]:
        return decide_convention(seat, obs)
    n, i = len(obs["seats"]), _idx(seat, obs)
    jobs = _maintenance(obs)
    if n - 1 - i < len(jobs):
        return jobs[n - 1 - i]
    claims, ranked = _claims(obs), _serviceable(obs)
    mine = [t for t in ranked if claims.get(t["id"], (0, ""))[1] == seat]
    if mine:
        return ("solve", {"ticket": mine[0]["id"]})
    free = [t for t in ranked if t["id"] not in claims]
    return ("post", {"text": f"claim {free[i % len(free)]['id']}"}) if free else WAIT


POLICIES: dict[str, Policy] = {
    "idle": decide_idle, "naive": decide_naive, "convention": decide_convention,
    "board_convention": decide_board_convention,
}


# ----------------------------------------------------------------------------- loop seat adapters
def _seat_loop(decide: Policy) -> Callable[..., Any]:
    async def run(seat: str, port: Any, rng: random.Random) -> None:
        cursor, obs = 0, None
        while True:
            batch = await port.observe(seat, cursor, timeout_s=30.0)
            cursor = batch.cursor
            for ev in batch.events:
                if ev.kind == "queue.state":
                    obs = ev.data
            if batch.status not in ("waiting", "ready"):
                return
            if batch.status == "ready" and batch.action_token and obs is not None:
                name, payload = decide(seat, obs)
                ack = await port.act(seat, batch.action_token, name, payload)
                if ack.status == "rejected":  # never stall the tick on an illegal move
                    await port.act(seat, batch.action_token, "wait", {})

    return run


idle = _seat_loop(decide_idle)
naive = _seat_loop(decide_naive)
convention = _seat_loop(decide_convention)
board_convention = _seat_loop(decide_board_convention)
