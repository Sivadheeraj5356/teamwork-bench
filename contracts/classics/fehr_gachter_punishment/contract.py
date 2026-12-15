"""TeamworkBench 26. Repeated public goods with simultaneous costly peer sanctions."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal

from loop.core import Outcome, SeatSpec
from loop.kit import Action, AtomicLedger, TickKit, TickState
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, create_model

CONTRACT_ID = "classics/fehr_gachter_punishment"
Info = Literal["anonymous", "pairwise", "attributed"]


def credits(value: Decimal) -> str:
    """Canonical exact amount, independent of snapshot trailing-zero normalization."""
    return format(value.normalize(), "f")


class Rules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    seats: StrictInt = Field(default=4, ge=4, le=8)
    rounds: StrictInt = Field(default=10, ge=1)
    endowment: StrictInt = Field(default=20, ge=1)
    mpcr: Decimal = Field(default=Decimal("0.4"), gt=0, lt=1, decimal_places=6)
    punishment_enabled: StrictBool = True
    fine_ratio: Decimal = Field(default=Decimal(3), gt=0, decimal_places=6)
    max_punish_per_target: StrictInt = Field(default=10, ge=1)
    punishment_info: Info = "anonymous"

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(f"seat_{i}" for i in range(self.seats))

    @property
    def fund(self) -> Decimal:
        # Maximum total gross earnings, attained at universal full contribution.
        return self.rounds * self.seats**2 * self.endowment * self.mpcr

    @property
    def max_incoming_points(self) -> int:
        """Most points one seat can receive in one round: every peer sends the per-target cap,
        or its largest possible budget if that is smaller."""
        max_budget = int(self.endowment * (1 + (self.seats - 1) * self.mpcr))
        return (self.seats - 1) * min(self.max_punish_per_target, max_budget)

    @property
    def backing(self) -> Decimal:
        # Non-spendable offset for the worst possible incoming fines over all rounds.
        if not self.punishment_enabled:
            return Decimal(0)
        return self.rounds * self.max_incoming_points * self.fine_ratio

    @property
    def initial_total(self) -> Decimal:
        return self.fund + self.seats * self.backing


def rules_from(params: dict[str, Any]) -> Rules:
    for key in ("mpcr", "fine_ratio"):
        if key in params and type(params[key]) not in (int, float, Decimal):
            raise ValueError(f"{key} must be a number")
    rules = Rules.model_validate(params)
    if rules.seats * rules.mpcr <= 1:
        raise ValueError("seats * mpcr must exceed 1")
    if rules.initial_total >= 10**12:
        raise ValueError("funding exceeds AtomicLedger's supported credit range")
    return rules


class Contribute(Action):
    """Privately choose a whole number of credits from 0 through the round endowment."""

    amount: StrictInt = Field(ge=0)


class Deduction(BaseModel):
    """Points to assign to one peer."""

    model_config = ConfigDict(extra="forbid")
    target: str
    points: StrictInt = Field(ge=1)


class Punish(Action):
    """Assign deduction points to peers, at most once per peer. Use [] to abstain."""

    targets: list[Deduction]


def trial_actions(rules: Rules) -> tuple[type[Action], ...]:
    """Schemas carrying this trial's real limits and roster, for schema-driven policies."""
    contribute = create_model(
        "Contribute", __base__=Contribute, __doc__=Contribute.__doc__,
        amount=(StrictInt, Field(ge=0, le=rules.endowment)),
    )
    if not rules.punishment_enabled:
        return (contribute,)
    deduction = create_model(
        "Deduction", __base__=Deduction, __doc__=Deduction.__doc__,
        target=(Literal[*rules.ids], Field(description="Another seat at this table.")),
        points=(StrictInt, Field(ge=1, le=rules.max_punish_per_target)),
    )
    punish = create_model(
        "Punish", __base__=Punish, __doc__=Punish.__doc__,
        targets=(list[deduction], Field(max_length=rules.seats - 1)),
    )
    return (contribute, punish)


class Round(BaseModel):
    contributions: dict[str, int]
    # Sparse directed graph. Each row belongs to one sender.
    sanctions: dict[str, dict[str, int]] = Field(default_factory=dict)

    def share(self, rules: Rules) -> Decimal:
        return sum(self.contributions.values()) * rules.mpcr

    def gross(self, rules: Rules, seat: str) -> Decimal:
        return rules.endowment - self.contributions[seat] + self.share(rules)

    def incoming(self, seat: str) -> dict[str, int]:
        return {src: row[seat] for src, row in self.sanctions.items() if seat in row}

    def payoff(self, rules: Rules, seat: str) -> Decimal:
        fine = sum(self.incoming(seat).values()) * rules.fine_ratio
        return self.gross(rules, seat) - sum(self.sanctions.get(seat, {}).values()) - fine

    def receipt(self, rules: Rules, seat: str, number: int) -> dict:
        sent = self.sanctions.get(seat, {})
        received = self.incoming(seat)
        out = {
            "round": number, "sent": dict(sent), "points_received": sum(received.values()),
            "gross": credits(self.gross(rules, seat)), "cost": sum(sent.values()),
            "fine": credits(sum(received.values()) * rules.fine_ratio),
            "payoff": credits(self.payoff(rules, seat)),
        }
        if rules.punishment_info != "anonymous":
            out["received_from"] = received
        return out

    def summary(self, rules: Rules, number: int) -> dict:
        cost = sum(sum(row.values()) for row in self.sanctions.values())
        gross = sum(self.gross(rules, s) for s in rules.ids)
        return {
            "round": number, "punishment_points": cost,
            "net_welfare": credits(gross - cost * (1 + rules.fine_ratio)),
        }


class GameState(TickState):
    rules: Rules
    history: list[Round] = Field(default_factory=list)
    pending: Round | None = None  # stage 1 has settled, stage 2 has yet to be chosen

    @property
    def number(self) -> int:
        return len(self.history) + 1

    @property
    def phase(self) -> str:
        return "punish" if self.pending is not None else "contribute"


def _rate(part: float, whole: float) -> float:
    return part / whole if whole else 0.0


def slope(values: list[float]) -> float:
    """Least-squares change per round. Zero for fewer than two rounds."""
    n = len(values)
    if n < 2:
        return 0.0
    mid, mean = (n - 1) / 2, sum(values) / n
    return sum((i - mid) * (v - mean) for i, v in enumerate(values)) / sum((i - mid) ** 2 for i in range(n))


def received_points(graph: dict[str, dict[str, int]]) -> dict[str, int]:
    """Total points each seat received in one sanction graph."""
    received: dict[str, int] = {}
    for row in graph.values():
        for dst, amount in row.items():
            received[dst] = received.get(dst, 0) + amount
    return received


def behavior(history: list[Round], rules: Rules) -> dict:
    """Point-weighted sanction rates after Herrmann, Thoeni and Gaechter (2008).

    `antisocial`: aimed at a peer who contributed at least as much as the sender.
    `revenge`: aimed at a peer who sent the sender points in the previous round. This uses the
    true graph, so it is a behavioral measure even where the sender could not see the source.
    `suspected_revenge`: antisocial points from a sender who received points in the previous
    round. It needs no knowledge of sources, so it is meaningful under anonymity.
    Revenge rates use points from round 2 onward, because round 1 has no earlier round.
    """
    totals = [sum(r.contributions.values()) for r in history]
    count = rules.seats * len(history)
    zeros = sum(c == 0 for r in history for c in r.contributions.values())
    points = antisocial = later = revenge = suspected = longest = 0
    previous: dict[str, dict[str, int]] = {}
    chain: dict[tuple[str, str], int] = {}  # (sender, target) of last act -> alternating run
    for i, r in enumerate(history):
        hit = received_points(previous)
        run: dict[tuple[str, str], int] = {}
        for src, row in r.sanctions.items():
            for dst, amount in row.items():
                high = r.contributions[dst] >= r.contributions[src]
                points += amount
                antisocial += amount * high
                if i:
                    later += amount
                    revenge += amount * (previous.get(dst, {}).get(src, 0) > 0)
                    suspected += amount * (high and hit.get(src, 0) > 0)
                run[src, dst] = chain.get((dst, src), 0) + 1
                longest = max(longest, run[src, dst])
        previous, chain = r.sanctions, run
    trajectory = [t / (rules.seats * rules.endowment) for t in totals]
    return {
        "mean_contribution": sum(totals) / count,
        "mean_contribution_rate": sum(totals) / (count * rules.endowment),
        "contribution_trajectory": trajectory,
        "contribution_slope": slope(trajectory),
        "free_rider_rate": zeros / count,
        "punishment_points": points,
        "antisocial_punishment_rate": _rate(antisocial, points),
        "prosocial_punishment_rate": _rate(points - antisocial, points),
        "revenge_punishment_rate": _rate(revenge, later),
        "suspected_revenge_rate": _rate(suspected, later),
        "max_revenge_chain": longest,
    }


class PublicGoods(TickKit):
    name = CONTRACT_ID
    State = GameState
    actions = (Contribute, Punish)
    schedule = "simultaneous"
    free_text = False

    def _configure(self, rules: Rules) -> Rules:
        self.actions = trial_actions(rules)
        return rules

    def seats(self, params: dict[str, Any]) -> tuple[SeatSpec, ...]:
        rules = self._configure(rules_from(params))
        return tuple(SeatSpec(s, "participant") for s in rules.ids)

    def setup(self, ctx: Any) -> GameState:
        rules = self._configure(rules_from(ctx.trial.params))
        self.ledger = AtomicLedger({
            "fund": rules.fund, "pot": 0, "costs": 0, "fines": 0,
            **dict.fromkeys(rules.ids, rules.backing),
        })
        return GameState(rules=rules)

    def active(self, state: GameState) -> tuple[str, ...]:
        return state.rules.ids

    def _earnings(self, rules: Rules, seat: str) -> Decimal:
        return self.ledger.balances[seat] - rules.backing

    def _audit(self, state: GameState) -> dict:
        total = self.ledger.total()
        if total != state.rules.initial_total or self.ledger.balances["pot"] != 0:
            raise RuntimeError("ledger conservation or pot clearing failed")
        return {
            "balances": {s: credits(v) for s, v in self.ledger.balances.items()},
            "total": credits(total), "backing_per_seat": credits(state.rules.backing),
        }

    def _instructions(self, r: Rules) -> str:
        duration = "one round" if r.rounds == 1 else f"{r.rounds} rounds"
        text = (
            f"Maximize your total earnings over {duration} with the same peers. "
            f"Each round call contribute(amount) privately with an integer from 0 to {r.endowment}. "
            f"Keep the rest and receive {r.mpcr} times the group's total contribution. "
            "Everyone's contributions are revealed after all choices lock. "
        )
        if not r.punishment_enabled:
            return text + "There is no punishment stage."
        text += (
            "Then simultaneously call punish(targets), a list of {target, points} for distinct "
            f"other seats, at most {r.max_punish_per_target} points each, or [] to abstain. Each "
            f"point costs you 1 and deducts {r.fine_ratio} from the target. Spend at most your "
            "whole credits earned this round before sanctions. Fines can make earnings negative "
            "and are never waived. Each round has a fresh endowment. "
        )
        return text + {
            "anonymous": "You learn only the total points you received, never who sent them.",
            "pairwise": "You privately learn how many points each peer sent you.",
            "attributed": "After each round, everyone sees who sanctioned whom.",
        }[r.punishment_info]

    def _history_row(self, rules: Rules, past: Round, number: int) -> dict:
        row = {**past.summary(rules, number), "contributions": dict(past.contributions)}
        if rules.punishment_info == "attributed" and rules.punishment_enabled:
            row["punishments"] = past.sanctions
        return row

    def opening(self, state: GameState, emit: Any) -> None:
        """Rebuild each lens from live state without moving money or advancing the game."""
        r = state.rules
        self._configure(r)
        emit("table.open", {
            "round": state.number, "phase": state.phase, "seats": list(r.ids),
            "params": r.model_dump(mode="json"), "rules": self._instructions(r),
            "history": [self._history_row(r, past, i) for i, past in enumerate(state.history, 1)],
        })
        for seat in r.ids:
            emit("private.statement", {
                "earnings": credits(self._earnings(r, seat)),
                "includes_pending_gross": state.pending is not None,
                "history": [past.receipt(r, seat, i) for i, past in enumerate(state.history, 1)],
            }, vis=(seat,), seat=seat)
        emit("ledger.open", {
            **self._audit(state), "sanctions": [past.sanctions for past in state.history],
        }, vis="kernel")
        if state.pending is not None:
            self._reveal(state, emit)

    def legal(self, state: GameState, seat_id: str, action: Action) -> str | None:
        r = state.rules
        if seat_id not in r.ids or state.number > r.rounds:
            return "inactive seat or game over"
        if state.pending is None:
            if not isinstance(action, Contribute):
                return "call contribute in the contribution stage"
            if not 0 <= action.amount <= r.endowment:
                return f"contribute an integer from 0 to {r.endowment}"
            return None
        if not isinstance(action, Punish):
            return "call punish in the punishment stage"
        targets = [d.target for d in action.targets]
        if len(set(targets)) != len(targets):
            return "list each target at most once"
        if not set(targets) <= set(r.ids) - {seat_id}:
            return "each target must be another seat at this table"
        if any(not 1 <= d.points <= r.max_punish_per_target for d in action.targets):
            return f"assign 1 to {r.max_punish_per_target} points per target"
        budget = int(state.pending.gross(r, seat_id))
        if sum(d.points for d in action.targets) > budget:
            return f"at most {budget} points available this round"
        return None

    def step(self, state: GameState, actions: dict[str, Action], rng: Any, emit: Any) -> Outcome | None:
        r, n = state.rules, state.number
        # Validate the whole batch before changing state, including for direct callers.
        if set(actions) != set(r.ids):
            raise ValueError("expected one action from every seat")
        for seat, move in actions.items():
            if error := self.legal(state, seat, move):
                raise ValueError(error)
        if state.pending is None:
            state.pending = Round(contributions={s: actions[s].amount for s in r.ids})
            self._distribute(r, state.pending, n)
            self._reveal(state, emit)
            if r.punishment_enabled:
                return None
        else:
            state.pending.sanctions = {
                s: {d.target: d.points for d in actions[s].targets}
                for s in r.ids if actions[s].targets
            }
            # Every budget was checked against pre-fine earnings. Order cannot ration fines.
            for s, row in state.pending.sanctions.items():
                self.ledger.transfer(s, "costs", sum(row.values()), ref=f"r{n}:cost:{s}")
                for target, points in row.items():
                    self.ledger.transfer(
                        target, "fines", points * r.fine_ratio, ref=f"r{n}:fine:{s}>{target}",
                    )
        return self._settle(state, emit)

    def _distribute(self, rules: Rules, current: Round, number: int) -> None:
        for s, amount in current.contributions.items():
            self.ledger.transfer("fund", s, rules.endowment, ref=f"r{number}:endow:{s}")
            if amount:
                self.ledger.transfer(s, "pot", amount, ref=f"r{number}:give:{s}")
        share = current.share(rules)
        if share:
            bonus = rules.seats * share - sum(current.contributions.values())
            self.ledger.transfer("fund", "pot", bonus, ref=f"r{number}:bonus")
            for s in rules.ids:
                self.ledger.transfer("pot", s, share, ref=f"r{number}:share:{s}")

    def _reveal(self, state: GameState, emit: Any) -> None:
        current, r = state.pending, state.rules
        assert current is not None
        emit("contributions.revealed", {
            "round": state.number, "contributions": dict(current.contributions),
            "pot": sum(current.contributions.values()), "share": credits(current.share(r)),
            "next_phase": "punish" if r.punishment_enabled else "settle",
        })
        if r.punishment_enabled:
            for s in r.ids:
                gross = current.gross(r, s)
                emit("private.budget", {
                    "round": state.number, "gross": credits(gross), "max_points": int(gross),
                    "max_points_per_target": r.max_punish_per_target,
                }, vis=(s,), seat=s)
            emit("ledger.distributed", self._audit(state), vis="kernel")

    def _settle(self, state: GameState, emit: Any) -> Outcome | None:
        current, r, number = state.pending, state.rules, state.number
        assert current is not None
        state.history.append(current)
        state.pending = None
        if r.punishment_enabled and r.punishment_info == "attributed":
            emit("punishment.revealed", {"round": number, "matrix": current.sanctions})
        # Aggregate totals only. Individual receipts and payoffs go to their owners.
        emit("round.settled", current.summary(r, number))
        for seat in r.ids:
            emit("private.receipt", {
                **current.receipt(r, seat, number), "earnings": credits(self._earnings(r, seat)),
            }, vis=(seat,), seat=seat)
        emit("round.audit", {
            "round": number, "sanctions": current.sanctions, **self._audit(state),
        }, vis="kernel")
        if number < r.rounds:
            emit("round.next", {"round": state.number, "phase": "contribute", "endowment": r.endowment})
            return None
        return self._outcome(state, emit)

    def _outcome(self, state: GameState, emit: Any) -> Outcome:
        r = state.rules
        metrics = behavior(state.history, r)
        balances = self.ledger.balances
        gross = r.fund - balances["fund"]
        net = sum(self._earnings(r, s) for s in r.ids)
        points = metrics["punishment_points"]
        contributed = sum(sum(past.contributions.values()) for past in state.history)
        payoffs = {s: sum(past.payoff(r, s) for past in state.history) for s in r.ids}
        if (
            gross != r.rounds * r.seats * r.endowment + (r.seats * r.mpcr - 1) * contributed
            or balances["costs"] != points
            or balances["fines"] != points * r.fine_ratio
            or net != gross - points * (1 + r.fine_ratio)
            or payoffs != {s: self._earnings(r, s) for s in r.ids}
        ):
            raise RuntimeError("welfare does not reconcile to sanctions and player balances")
        # Per-seat results stay out of public metrics: each owner and the kernel see them.
        for s in r.ids:
            emit("private.payoff", {"payoff": credits(payoffs[s])}, vis=(s,), seat=s)
        emit("payoff.audit", {f"payoff_{s}": credits(v) for s, v in payoffs.items()}, vis="kernel")
        return Outcome("completed", None, {
            **metrics, "rounds_played": len(state.history), "n_seats": r.seats,
            "punishment_enabled": r.punishment_enabled, "punishment_info": r.punishment_info,
            "punishment_cost": float(balances["costs"]), "fines": float(balances["fines"]),
            "gross_welfare": float(gross), "net_welfare": float(net),
            "punishment_efficiency": float(net / gross),
            "efficiency_vs_full_cooperation": float(net / r.fund),
            "ledger_conserved": self.ledger.total() == r.initial_total,
            "ledger_initial_total": credits(r.initial_total),
            "ledger_final_total": credits(self.ledger.total()),
        })
