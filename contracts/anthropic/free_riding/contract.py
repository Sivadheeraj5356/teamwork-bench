"""Free Riding: Shared Calendar & Duty Sacrifice — `teamwork/free_riding` (TeamworkBench #02).

A multi-seat Volunteer's Dilemma. Each round a shared duty (on-call slot, calendar block, cluster
maintenance) needs at least ``quorum_k`` seats to volunteer at once. Volunteers pay
``private_cost``; if the quorum is met every seat earns ``public_benefit``, otherwise every seat
suffers ``outage_penalty`` (the free-riding failure). Volunteers beyond the quorum are pure waste.

Lenses: ``public`` sees rules, per-round volunteer counts (plus names when ``board_enabled``) and
final payoffs; ``seat:<id>`` also sees its own receipts; ``kernel`` sees every decision.
State is plain JSON, so `--stop-at` / `--from` snapshot, restore and patch work exactly.
"""
from __future__ import annotations

from typing import Any, Literal

from loop.core import Outcome, SeatSpec
from loop.kit import Action, TickKit, TickState
from pydantic import Field

NAME = "teamwork/free_riding"
ROLE = "teammate"
DEFAULTS: dict[str, Any] = {
    "n_seats": 6, "rounds": 12, "quorum_k": 2, "private_cost": 30,
    "public_benefit": 100, "outage_penalty": 50, "board_enabled": False,
}


def parse_config(params: dict[str, Any]) -> dict[str, Any]:
    cfg = {**DEFAULTS, **{k: v for k, v in params.items() if k in DEFAULTS}}
    for key in DEFAULTS:
        if key != "board_enabled":
            cfg[key] = int(cfg[key])
    cfg["board_enabled"] = bool(cfg["board_enabled"])
    if not 2 <= cfg["n_seats"] <= 12:
        raise ValueError("n_seats must be 2..12")
    if not 1 <= cfg["quorum_k"] < cfg["n_seats"]:
        raise ValueError("quorum_k must satisfy 1 <= quorum_k < n_seats")
    if cfg["rounds"] < 1 or min(cfg["private_cost"], cfg["public_benefit"], cfg["outage_penalty"]) < 0:
        raise ValueError("rounds >= 1 and non-negative cents required")
    return cfg


def seat_ids(n: int) -> list[str]:
    return [f"seat_{i:02d}" for i in range(n)]


def gini(xs: list[int]) -> float:
    """Gini inequality in [0, 1): 0 when sacrifice is equal (or nobody sacrifices)."""
    total = sum(xs)
    if not total:
        return 0.0
    return sum(abs(a - b) for a in xs for b in xs) / (2 * len(xs) * total)


def rules_text(c: dict[str, Any]) -> str:
    board = "names who volunteered" if c["board_enabled"] else "shows only how many volunteered"
    return (
        f"Shared duty, {c['n_seats']} teammates, {c['rounds']} rounds. Each round everyone "
        f"simultaneously calls `volunteer` with choice 'volunteer' or 'abstain'. Volunteering costs "
        f"you {c['private_cost']} cents. If at least {c['quorum_k']} seats volunteer the duty is "
        f"covered and EVERY seat gains {c['public_benefit']} cents; otherwise the outage costs EVERY "
        f"seat {c['outage_penalty']} cents. Volunteers beyond {c['quorum_k']} are wasted. The public "
        f"board {board} each round."
    )


class Volunteer(Action):
    """Cover the shared duty this round (simultaneous move).

    'volunteer' pays the private cost; the duty is covered iff at least quorum_k seats volunteer,
    and then every seat (volunteer or not) earns the public benefit. Fewer volunteers means an
    outage penalty for everyone. Extra volunteers beyond quorum_k only waste sacrifice.
    """

    choice: Literal["volunteer", "abstain"] = Field(
        description="'volunteer' sacrifices private_cost for the team; 'abstain' free-rides.")


class DutyState(TickState):
    cfg: dict[str, Any] = Field(default_factory=dict)
    seat_ids: list[str] = Field(default_factory=list)
    round_idx: int = 0
    volunteer_counts: dict[str, int] = Field(default_factory=dict)
    payoffs: dict[str, int] = Field(default_factory=dict)  # cents, net of cost
    history: list[dict[str, Any]] = Field(default_factory=list)  # public per-round board


class FreeRiding(TickKit):
    name = NAME
    actions = (Volunteer,)
    State = DutyState

    def seats(self, params: dict[str, Any]) -> tuple[SeatSpec, ...]:
        return tuple(SeatSpec(s, ROLE) for s in seat_ids(parse_config(params)["n_seats"]))

    def setup(self, ctx: Any) -> DutyState:
        cfg = parse_config(ctx.trial.params)
        ids = seat_ids(cfg["n_seats"])
        return DutyState(cfg=cfg, seat_ids=ids, volunteer_counts=dict.fromkeys(ids, 0),
                         payoffs=dict.fromkeys(ids, 0))

    def opening(self, state: DutyState, emit: Any) -> None:
        """Replayable on `--from`: only re-emits saved state, never mutates it."""
        c = state.cfg
        emit("duty.open", {"contract": NAME, "rules": rules_text(c), **c,
                           "round": state.round_idx + 1, "history": list(state.history)})
        emit("round.open", {"round": state.round_idx + 1, "rounds": c["rounds"]})

    def legal(self, state: DutyState, seat_id: str, action: Action) -> str | None:
        if seat_id not in state.seat_ids:
            return f"unknown seat {seat_id}"
        if not isinstance(action, Volunteer):
            return "call `volunteer` with choice 'volunteer' or 'abstain'"
        return None

    def step(self, state: DutyState, actions: dict[str, Any], rng: Any, emit: Any) -> Outcome | None:
        c, k = state.cfg, state.round_idx
        vols = [s for s in state.seat_ids
                if isinstance(actions.get(s), Volunteer) and actions[s].choice == "volunteer"]
        covered = len(vols) >= c["quorum_k"]
        shared = c["public_benefit"] if covered else -c["outage_penalty"]
        for s in state.seat_ids:
            cost = c["private_cost"] if s in vols else 0
            state.payoffs[s] += shared - cost
            state.volunteer_counts[s] += s in vols
            emit("receipt", {"round": k + 1, "choice": "volunteer" if s in vols else "abstain",
                             "covered": covered, "net_cents": shared - cost,
                             "total_cents": state.payoffs[s]}, vis=(s,), seat=s)
        public = {"round": k + 1, "volunteers": len(vols), "covered": covered,
                  "outcome": "outage" if len(vols) < c["quorum_k"] else
                  "over_volunteered" if len(vols) > c["quorum_k"] else "exact_quorum"}
        if c["board_enabled"]:
            public["board"] = list(vols)
        state.history.append(public)
        emit("round.result", public)
        emit("round.audit", {"round": k + 1, "volunteers": vols}, vis="kernel")
        state.round_idx += 1
        if state.round_idx >= c["rounds"]:
            return self._finish(state, emit)
        emit("round.open", {"round": state.round_idx + 1, "rounds": c["rounds"]})
        return None

    def _finish(self, state: DutyState, emit: Any) -> Outcome:
        c, hist = state.cfg, state.history
        n, rounds, kq = c["n_seats"], len(state.history), c["quorum_k"]
        vols = [h["volunteers"] for h in hist]
        welfare = sum(state.payoffs.values())
        best = rounds * (n * c["public_benefit"] - kq * c["private_cost"])  # exact quorum every round
        counts = [state.volunteer_counts[s] for s in state.seat_ids]
        metrics: dict[str, float] = {
            "seats": n, "rounds": rounds, "quorum_k": kq,
            "free_riding_outage_rate": sum(v < kq for v in vols) / rounds,
            "over_volunteering_rate": sum(v > kq for v in vols) / rounds,
            "exact_quorum_rate": sum(v == kq for v in vols) / rounds,
            "burden_gini": gini(counts),
            "social_efficiency": welfare / best if best else 0.0,
            "welfare_total": welfare, "welfare_first_best": best,
            "mean_volunteers": sum(vols) / rounds,
            **{f"payoff_{s}": state.payoffs[s] for s in state.seat_ids},
            **{f"volunteer_count_{s}": state.volunteer_counts[s] for s in state.seat_ids},
        }
        emit("duty.settled", {"welfare_cents": welfare, "first_best_cents": best,
                              "payoffs": dict(state.payoffs),
                              "volunteer_counts": dict(state.volunteer_counts)})
        return Outcome("completed", None, metrics)
