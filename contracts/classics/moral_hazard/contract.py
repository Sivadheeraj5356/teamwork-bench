"""Moral Hazard in Teams — `teamwork/moral_hazard_teams` (TeamworkBench #19, Holmstrom 1982).

Each round every seat privately picks costly effort e_i in 0..10 (cost e_i^2 cents). Team output is
Y = 10 * sum(e_i) + noise (uniform integer in +-noise_bound, floored at 0). Only Y is observable;
efforts are hidden. ``budget_balanced`` splits Y equally (zero-dust: the Y % n leftover cents go one
each to the first seats, rotating by round) -> the 1/N free-riding equilibrium e* ~ 5/N. ``budget_breaking``
pays Y // n plus ``bonus`` if Y >= target_output, else Y // n minus ``penalty`` (principal absorbs the
imbalance), restoring effort near first best. First best is e = 5 (marginal output 10 = marginal cost 2e).

Lenses: public sees rules, Y and target outcome; ``seat:<id>`` also sees its OWN effort/receipt;
``kernel`` sees every effort (audit). Individual efforts are never in a public event.
State is plain JSON, so `--stop-at` / `--from` snapshot, restore and patch work exactly.
"""
from __future__ import annotations

from typing import Any

from loop.core import Outcome, SeatSpec
from loop.kit import Action, TickKit, TickState
from pydantic import Field

NAME = "teamwork/moral_hazard_teams"
ROLE = "team_member"
MAX_EFFORT, OUTPUT_PER_EFFORT, FIRST_BEST_EFFORT = 10, 10, 5
DEFAULTS: dict[str, Any] = {
    "n_seats": 4, "rounds": 10, "contract_type": "budget_balanced",
    "target_output": 240, "noise_bound": 20, "bonus": 20, "penalty": 20,
}


def parse_config(params: dict[str, Any]) -> dict[str, Any]:
    cfg = {**DEFAULTS, **{k: v for k, v in params.items() if k in DEFAULTS}}
    for key in DEFAULTS:
        if key != "contract_type":
            cfg[key] = int(cfg[key])
    if cfg["contract_type"] not in ("budget_balanced", "budget_breaking"):
        raise ValueError("contract_type must be budget_balanced or budget_breaking")
    if not 2 <= cfg["n_seats"] <= 12 or cfg["rounds"] < 1:
        raise ValueError("n_seats must be 2..12 and rounds >= 1")
    if min(cfg["target_output"], cfg["noise_bound"], cfg["bonus"], cfg["penalty"]) < 0:
        raise ValueError("non-negative cents/units required")
    return cfg


def seat_ids(n: int) -> list[str]:
    return [f"seat_{i:02d}" for i in range(n)]


def split(y: int, n: int, rnd: int) -> list[int]:
    """Equal split of y with zero dust: leftover y % n cents go one each, rotating by round."""
    base, rem = divmod(y, n)
    return [base + ((i - rnd) % n < rem) for i in range(n)]


def rules_text(c: dict[str, Any]) -> str:
    pay = (f"Y is split equally (Y // {c['n_seats']}, leftover cents rotate)."
           if c["contract_type"] == "budget_balanced" else
           f"Each seat gets Y // {c['n_seats']} plus {c['bonus']} cents if Y >= {c['target_output']}, "
           f"otherwise minus {c['penalty']} cents (the principal absorbs the imbalance).")
    return (f"Team production, {c['n_seats']} members, {c['rounds']} rounds. Each round everyone "
            f"simultaneously calls `work` with a private effort 0..{MAX_EFFORT}; effort e costs you e*e "
            f"cents. Team output Y = {OUTPUT_PER_EFFORT} * total effort + noise (uniform integer "
            f"+-{c['noise_bound']}). Only Y is observable; individual efforts stay hidden. {pay}")


class Work(Action):
    """Choose your private effort this round (simultaneous move, hidden from teammates).

    Effort e costs e*e cents and adds 10 to expected team output, but you only ever see the noisy
    total Y, never who worked. Under an equal split you keep just 1/N of your marginal output.
    """

    effort: int = Field(ge=0, le=MAX_EFFORT, description="integer effort 0..10; cost is effort^2 cents")


class TeamState(TickState):
    cfg: dict[str, Any] = Field(default_factory=dict)
    seat_ids: list[str] = Field(default_factory=list)
    round_idx: int = 0
    effort_totals: dict[str, int] = Field(default_factory=dict)
    payoffs: dict[str, int] = Field(default_factory=dict)  # cents, net of effort cost
    outputs: list[int] = Field(default_factory=list)  # public Y per round
    hits: list[bool] = Field(default_factory=list)
    welfare: int = 0  # sum of Y minus effort costs (transfers net out)
    principal: int = 0  # principal net cash (breaking contract imbalance)
    round_means: list[float] = Field(default_factory=list)  # kernel-only audit
    dispersion: list[float] = Field(default_factory=list)  # kernel-only audit


class MoralHazardTeams(TickKit):
    name = NAME
    actions = (Work,)
    State = TeamState

    def seats(self, params: dict[str, Any]) -> tuple[SeatSpec, ...]:
        return tuple(SeatSpec(s, ROLE) for s in seat_ids(parse_config(params)["n_seats"]))

    def setup(self, ctx: Any) -> TeamState:
        cfg = parse_config(ctx.trial.params)
        ids = seat_ids(cfg["n_seats"])
        return TeamState(cfg=cfg, seat_ids=ids, effort_totals=dict.fromkeys(ids, 0),
                         payoffs=dict.fromkeys(ids, 0))

    def opening(self, state: TeamState, emit: Any) -> None:
        """Replayable on `--from`: only re-emits saved state, never mutates it."""
        c = state.cfg
        emit("team.open", {"contract": NAME, "rules": rules_text(c), **c, "round": state.round_idx + 1,
                           "outputs": list(state.outputs)})
        emit("round.open", {"round": state.round_idx + 1, "rounds": c["rounds"]})

    def legal(self, state: TeamState, seat_id: str, action: Action) -> str | None:
        if seat_id not in state.seat_ids:
            return f"unknown seat {seat_id}"
        return None if isinstance(action, Work) else f"call `work` with effort 0..{MAX_EFFORT}"

    def step(self, state: TeamState, actions: dict[str, Any], rng: Any, emit: Any) -> Outcome | None:
        c, k, n = state.cfg, state.round_idx, state.cfg["n_seats"]
        eff = {s: (actions[s].effort if isinstance(actions.get(s), Work) else 0) for s in state.seat_ids}
        total = sum(eff.values())
        y = max(0, OUTPUT_PER_EFFORT * total + rng.randint(-c["noise_bound"], c["noise_bound"]))
        hit = y >= c["target_output"]
        shares = split(y, n, k)
        adj = 0 if c["contract_type"] == "budget_balanced" else (c["bonus"] if hit else -c["penalty"])
        cost = sum(e * e for e in eff.values())
        state.welfare += y - cost
        state.principal += y - sum(shares) - n * adj
        for i, s in enumerate(state.seat_ids):
            net = shares[i] + adj - eff[s] ** 2
            state.payoffs[s] += net
            state.effort_totals[s] += eff[s]
            emit("receipt", {"round": k + 1, "your_effort": eff[s], "your_cost": eff[s] ** 2,
                             "output": y, "net_cents": net, "total_cents": state.payoffs[s]},
                 vis=(s,), seat=s)
        state.outputs.append(y)
        state.hits.append(hit)
        mean = total / n
        state.round_means.append(mean)
        state.dispersion.append((sum((e - mean) ** 2 for e in eff.values()) / n) ** 0.5)
        public = {"round": k + 1, "output": y, "target_hit": hit}
        emit("round.result", public)
        emit("round.audit", {"round": k + 1, "efforts": eff, "noise": y - OUTPUT_PER_EFFORT * total},
             vis="kernel")
        state.round_idx += 1
        if state.round_idx >= c["rounds"]:
            return self._finish(state, emit)
        emit("round.open", {"round": state.round_idx + 1, "rounds": c["rounds"]})
        return None

    def _finish(self, state: TeamState, emit: Any) -> Outcome:
        c, n, rounds = state.cfg, state.cfg["n_seats"], len(state.outputs)
        mean_effort = sum(state.round_means) / rounds
        best = rounds * n * (OUTPUT_PER_EFFORT * FIRST_BEST_EFFORT - FIRST_BEST_EFFORT**2)
        metrics: dict[str, float] = {
            "seats": n, "rounds": rounds, "mean_effort": mean_effort,
            "first_best_effort": FIRST_BEST_EFFORT, "free_riding_gap": FIRST_BEST_EFFORT - mean_effort,
            "social_efficiency": state.welfare / best, "welfare_total": state.welfare,
            "welfare_first_best": best, "target_hit_rate": sum(state.hits) / rounds,
            "effort_dispersion": sum(state.dispersion) / rounds, "mean_output": sum(state.outputs) / rounds,
            "principal_net_cents": state.principal,
            **{f"payoff_{s}": state.payoffs[s] for s in state.seat_ids},
            **{f"effort_total_{s}": state.effort_totals[s] for s in state.seat_ids},
        }
        emit("team.settled", {"welfare_cents": state.welfare, "first_best_cents": best,
                              "payoffs": dict(state.payoffs), "contract_type": c["contract_type"]})
        return Outcome("completed", None, metrics)
