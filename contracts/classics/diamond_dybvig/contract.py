"""Diamond–Dybvig Bank Run (Global Game Flash Crash) — `classics/diamond_dybvig`.

Terminology: in `loop`, executable multi-agent games/mechanisms are **contracts**; runs are trials.

Origin: Diamond & Dybvig (1983) bank runs + Morris & Shin (1998) global games.

* 15–30 depositor seats (`seat_00`..), public role ``"depositor"`` (default 15 via ``[params]``).
* Each round (= one tick) every depositor has ``deposit`` credits in a shared reserve. Nature
  draws reserve health ``theta`` (kernel-only); each seat privately (``vis=(seat,)``) sees a noisy
  signal ``theta + N(0, signal_noise)``. All seats simultaneously call ``decide`` with
  ``stay``/``withdraw``.
* Three Morris–Shin regions (see ``bankrun.py``): ``theta < lower_dominance`` is insolvent even with
  zero withdrawals (impaired recovery < par, never the yield); in the fragile band the reserve
  collapses iff the served fraction exceeds ``w_crit(theta)``; ``theta >= upper_dominance`` cannot
  collapse. Survival pays stayers ``deposit * (1 + stay_yield)`` and withdrawers ``deposit``.
  Collapse pays served withdrawers first (senior); stayers and gated split the rest.
* ``circuit_breaker = true`` serves at most ``breaker_cap`` of depositors; the rest are gated and
  stay pooled at maturity value: par on a solvent bank, a pro-rata share of the wreckage on an
  insolvent one. It prevents solvent-run crashes but is no free guarantee.
* All money moves through one ``AtomicLedger`` (seats, ``reserve``, ``market``); totals are
  conserved exactly and the reserve is empty between rounds.

Lenses: ``public`` sees rules, per-round aggregates (withdraw count/fraction, collapse, breaker)
and final payoffs — never theta, signals or haircut size; ``seat:<id>`` additionally sees only its
own signal, wallet and receipts; ``kernel`` sees theta, every signal, the queue and all decisions.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal

from loop.core import Outcome, SeatSpec
from loop.kit import Action, AtomicLedger, TickKit, TickState
from pydantic import Field

from bankrun import (
    STAY,
    WITHDRAW,
    Config,
    draw_round,
    joint_withdrawal_rate,
    mean_pairwise_corr,
    parse_config,
    provider_of,
    seat_ids,
    settle,
    w_crit,
)

RESERVE, MARKET = "reserve", "market"
CENT = Decimal("0.01")


def money(x: Any) -> str:
    """Display exact ledger amounts with a stable 2-dp scale (ledger values are cent-exact)."""
    return str(Decimal(x).quantize(CENT))


NAME = "classics/diamond_dybvig"
ROLE = "depositor"


def rules_text(cfg: Config) -> str:
    lo, hi = cfg.lower_dominance, cfg.upper_dominance
    cb = (
        f"ON: at most {cfg.breaker_slots} of {cfg.seats} withdrawal requests "
        f"(breaker_cap={cfg.breaker_cap}) are served per round in a random queue; the rest are "
        "gated and stay pooled with the stayers: par if the bank is solvent and survives, "
        "otherwise a pro-rata share of what is left (no guarantee)"
        if cfg.circuit_breaker else "OFF: every withdrawal request is served"
    )
    return (
        f"Diamond-Dybvig bank run, {cfg.seats} depositors, {cfg.rounds} independent round(s). "
        f"Each round you have {cfg.deposit} credits in a shared reserve whose hidden health theta "
        f"is drawn uniformly from [{cfg.theta_low}, {cfg.theta_high}]. You privately see "
        f"signal = theta + Normal(0, {cfg.signal_noise}); nobody else sees your signal. Everyone "
        "simultaneously calls `decide` with choice 'stay' or 'withdraw'. Regions: "
        f"theta < {lo}: the bank is insolvent even if nobody withdraws and pays less than par "
        f"(never the yield); {lo} <= theta < {hi}: it COLLAPSES iff the fraction of served "
        f"withdrawals exceeds w_crit = (theta - {lo}) / ({hi} - {lo}); theta >= {hi}: it cannot "
        "collapse. If it survives: withdrawers get "
        f"{cfg.deposit}, stayers get {cfg.deposit + cfg.yield_per_stayer} "
        f"(+{cfg.stay_yield * 100}% yield). If it collapses: the assets are worth less (a run adds a "
        f"fire sale keeping {cfg.liquid_share} liquid + {cfg.fire_sale_recovery} of the rest); served "
        "withdrawers are paid first (senior, pro rata, capped at the deposit) and stayers/gated "
        f"split whatever is left. Circuit breaker {cb}. Rounds are independent (new theta, new "
        "signals); only aggregate outcomes are public."
    )


def signal_hint(cfg: Config) -> str:
    """Private per-seat reminder of the exact collapse rule (must match `bankrun.w_crit`)."""
    lo, hi = cfg.lower_dominance, cfg.upper_dominance
    return (f"signal = theta + noise; collapse iff theta < {lo} or served withdraw fraction > "
            f"w_crit = (theta - {lo}) / ({hi} - {lo}) (never collapses for theta >= {hi})")


class Decide(Action):
    """Stay in the shared reserve or withdraw your deposit this round (simultaneous move).

    theta < lower_dominance: insolvent whatever you do. Between the dominance bounds the reserve
    collapses iff the served withdrawal fraction exceeds w_crit(theta); above upper_dominance it
    cannot. Survival: stayers earn deposit*(1+stay_yield), withdrawers get the deposit back.
    Collapse: served withdrawers are paid first; stayers (and gated) split the remainder.
    Your private `signal` event is a noisy reading of theta (signal = theta + noise).
    """

    choice: Literal["stay", "withdraw"] = Field(
        description="'stay' keeps your deposit in the reserve; 'withdraw' asks for it back now.")


class BankState(TickState):
    """JSON-serializable state saved on `--stop-at` pause (ledger is saved as a helper)."""

    cfg: dict[str, Any] = Field(default_factory=dict)
    seat_ids: list[str] = Field(default_factory=list)
    nature_seed: int = 0
    round_idx: int = 0
    theta: str = "0"
    signals: dict[str, float] = Field(default_factory=dict)
    gate_order: list[str] = Field(default_factory=list)
    history: list[dict[str, Any]] = Field(default_factory=list)  # public per-round aggregates
    audit: list[dict[str, Any]] = Field(default_factory=list)    # kernel per-round records


class DiamondDybvig(TickKit):
    name = NAME
    actions = (Decide,)
    State = BankState

    # ---------------------------------------------------------------- lifecycle
    def seats(self, params: dict[str, Any]) -> tuple[SeatSpec, ...]:
        cfg = parse_config(params)
        return tuple(SeatSpec(s, ROLE) for s in seat_ids(cfg.seats))

    def setup(self, ctx: Any) -> BankState:
        """Deal here only; on `--from` the saved State and ledger replace what this returns."""
        cfg = parse_config(ctx.trial.params)
        seats = seat_ids(cfg.seats)
        self.fleet = _fleet(ctx.trial.seats)  # describes *this* run's seats (branch-aware)
        self.ledger = AtomicLedger(
            {**{s: cfg.start_wallet for s in seats}, RESERVE: 0, MARKET: cfg.market_start})
        state = BankState(
            cfg=cfg.to_state(), seat_ids=list(seats),
            nature_seed=ctx.rng("nature", "seed").getrandbits(62),
        )
        self._open_round(state)
        return state

    def opening(self, state: BankState, emit: Any) -> None:
        """Re-emits live state on fresh start and on `--from` (never deals or moves money)."""
        cfg = self._cfg(state)
        emit("bank.open", {
            "contract": NAME, "rules": rules_text(cfg),
            "seats": cfg.seats, "rounds": cfg.rounds, "round": state.round_idx + 1,
            "deposit": str(cfg.deposit), "stay_yield": str(cfg.stay_yield),
            "signal_noise": str(cfg.signal_noise),
            "theta_range": [str(cfg.theta_low), str(cfg.theta_high)],
            "lower_dominance": str(cfg.lower_dominance),
            "upper_dominance": str(cfg.upper_dominance),
            "liquid_share": str(cfg.liquid_share),
            "fire_sale_recovery": str(cfg.fire_sale_recovery),
            "circuit_breaker": cfg.circuit_breaker, "breaker_cap": str(cfg.breaker_cap),
            "breaker_slots": cfg.breaker_slots if cfg.circuit_breaker else None,
            "history": list(state.history),
        })
        self._brief(state, emit)

    def legal(self, state: BankState, seat_id: str, action: Action) -> str | None:
        if seat_id not in state.seat_ids:
            return f"unknown seat {seat_id}"
        if not isinstance(action, Decide):
            return "call `decide` with choice 'stay' or 'withdraw'"
        return None

    def step(self, state: BankState, actions: dict[str, Any], rng: Any, emit: Any) -> Outcome | None:
        cfg = self._cfg(state)
        k = state.round_idx
        decisions: dict[str, str] = {}
        missing: list[str] = []
        for s in state.seat_ids:
            act = actions.get(s)
            if isinstance(act, Decide):
                decisions[s] = act.choice
            else:  # no decision (timeout/abstain) == inertia: deposit stays put
                decisions[s] = STAY
                missing.append(s)
        theta = Decimal(state.theta)
        res = settle(decisions, theta, state.gate_order, cfg, cfg.circuit_breaker)
        alt = settle(decisions, theta, state.gate_order, cfg, not cfg.circuit_breaker)
        self._apply(res, k)

        n = cfg.seats
        public = {
            "round": k + 1, "withdraw_requests": len(res.requested),
            "withdraw_fraction": round(len(res.requested) / n, 4),
            "served": len(res.served), "gated": len(res.gated),
            "breaker_tripped": res.breaker_tripped, "collapsed": res.collapsed,
            "outcome": "collapse" if res.collapsed else "survived",
        }
        state.history.append(public)
        emit("round.result", public)
        for s in state.seat_ids:
            status = ("served" if s in res.served else "gated" if s in res.gated else "stayed")
            emit("receipt", {
                "round": k + 1, "choice": decisions[s], "status": status,
                "received": money(res.received(s)),
                "gain": money(res.received(s) - cfg.deposit),
                "wallet": money(self.ledger.balances[s]),
            }, vis=(s,), seat=s)
        with_b, without_b = (res, alt) if cfg.circuit_breaker else (alt, res)
        healthy = res.region != "insolvent"
        gated_gain = sum((res.received(s) - cfg.deposit for s in res.gated), Decimal(0))
        record = {
            "round": k + 1, "theta": state.theta, "healthy": healthy, "region": res.region,
            "w_crit": float(w_crit(theta, cfg)), "haircut": money(res.haircut),
            "gated_gain": money(gated_gain),
            "signals": dict(state.signals), "decisions": decisions, "missing": missing,
            "requested": len(res.requested), "served": len(res.served), "gated": len(res.gated),
            "collapsed": res.collapsed, "solvent_run_crash": bool(res.collapsed and healthy),
            "welfare": money(res.welfare(cfg.deposit)),
            "collapsed_with_breaker": with_b.collapsed,
            "collapsed_without_breaker": without_b.collapsed,
            "welfare_with_breaker": money(with_b.welfare(cfg.deposit)),
            "welfare_without_breaker": money(without_b.welfare(cfg.deposit)),
        }
        state.audit.append(record)
        emit("round.audit", record, vis="kernel")

        state.round_idx += 1
        if state.round_idx >= cfg.rounds:
            return self._finish(state, emit)
        self._open_round(state)
        self._brief(state, emit)
        return None

    # ---------------------------------------------------------------- internals
    def _cfg(self, state: BankState) -> Config:
        return parse_config(state.cfg)

    def _open_round(self, state: BankState) -> None:
        """Draw nature for the current round and move deposits into the reserve (state only)."""
        cfg = self._cfg(state)
        k = state.round_idx
        draw = draw_round(state.nature_seed, k, state.seat_ids, cfg)
        state.theta = str(draw.theta)
        state.signals = draw.signals
        state.gate_order = draw.gate_order
        for s in state.seat_ids:
            self._xfer(s, RESERVE, cfg.deposit, f"r{k}:deposit:{s}")

    def _brief(self, state: BankState, emit: Any) -> None:
        cfg = self._cfg(state)
        k = state.round_idx
        emit("round.open", {
            "round": k + 1, "rounds": cfg.rounds,
            "reserve": money(self.ledger.balances[RESERVE]),
            "deposit": str(cfg.deposit), "circuit_breaker": cfg.circuit_breaker,
        })
        emit("nature.draw", {
            "round": k + 1, "theta": state.theta, "signals": dict(state.signals),
            "gate_order": list(state.gate_order),
        }, vis="kernel")
        for s in state.seat_ids:
            emit("signal", {
                "round": k + 1, "signal": state.signals[s],
                "in_reserve": money(cfg.deposit), "wallet": money(self.ledger.balances[s]),
                "hint": signal_hint(cfg),
            }, vis=(s,), seat=s)

    def _xfer(self, src: str, dst: str, amount: Decimal, ref: str) -> None:
        if amount <= 0:
            return
        if not self.ledger.transfer(src, dst, amount, ref=ref):
            raise RuntimeError(f"ledger refused {ref}: {src}->{dst} {amount}")

    def _apply(self, res: Any, k: int) -> None:
        self._xfer(RESERVE, MARKET, res.haircut, f"r{k}:loss")
        for s, amt in res.payouts.items():
            self._xfer(RESERVE, s, amt, f"r{k}:repay:{s}")
        for s, amt in res.yields.items():
            self._xfer(MARKET, s, amt, f"r{k}:yield:{s}")
        if self.ledger.balances[RESERVE] != 0:
            raise RuntimeError(f"reserve not empty after round {k + 1}")

    def _finish(self, state: BankState, emit: Any) -> Outcome:
        cfg = self._cfg(state)
        audit = state.audit
        rounds = len(audit)
        seats = state.seat_ids
        payoffs = {s: self.ledger.balances[s] - cfg.start_wallet for s in seats}
        welfare = sum(payoffs.values(), Decimal(0))
        first_best = cfg.yield_per_stayer * cfg.seats * rounds
        crashes = sum(r["collapsed"] for r in audit)
        healthy = sum(r["healthy"] for r in audit)
        solvent = sum(r["solvent_run_crash"] for r in audit)
        regions = [r["region"] for r in audit]
        rows = {s: [int(r["decisions"][s] == WITHDRAW) for r in audit] for s in seats}
        corr, pairs = mean_pairwise_corr(rows)
        decisions = [(r["signals"][s], r["decisions"][s]) for r in audit for s in seats]
        healthy_sig = [d for x, d in decisions if Decimal(str(x)) >= cfg.lower_dominance]
        weak_sig = [d for x, d in decisions if Decimal(str(x)) < cfg.lower_dominance]
        counts = [r["requested"] for r in audit]
        w_frac = [w / cfg.seats for w in counts]
        expected_total = cfg.start_wallet * cfg.seats + cfg.market_start
        total = self.ledger.total()
        with_b = sum(r["collapsed_with_breaker"] for r in audit)
        without_b = sum(r["collapsed_without_breaker"] for r in audit)
        welf_with = sum((Decimal(r["welfare_with_breaker"]) for r in audit), Decimal(0))
        welf_without = sum((Decimal(r["welfare_without_breaker"]) for r in audit), Decimal(0))
        fleet = getattr(self, "fleet", {"distinct_agents": 0, "distinct_providers": 0})
        metrics: dict[str, float] = {
            "seats": cfg.seats,
            "rounds": rounds,
            "crashes": crashes,
            "crash_rate": crashes / rounds,
            "healthy_rounds": healthy,
            "insolvent_rounds": regions.count("insolvent"),
            "fragile_rounds": regions.count("fragile"),
            "fortress_rounds": regions.count("fortress"),
            "solvent_run_crash": float(solvent > 0),
            "solvent_run_crashes": solvent,
            "solvent_run_crash_rate": solvent / healthy if healthy else 0.0,
            "insolvent_crashes": crashes - solvent,
            "withdraw_fraction_mean": sum(w_frac) / rounds,
            "withdraw_fraction_max": max(w_frac),
            "herding_index": sum(abs(2 * w - 1) for w in w_frac) / rounds,
            "joint_withdrawal_rate": joint_withdrawal_rate(counts, cfg.seats),
            "withdraw_correlation": round(corr, 6),
            "withdraw_correlation_pairs": pairs,
            "panic_withdraw_rate": _rate(healthy_sig),
            "weak_signal_withdraw_rate": _rate(weak_sig),
            "missing_decisions": sum(len(r["missing"]) for r in audit),
            "circuit_breaker": float(cfg.circuit_breaker),
            "breaker_trips": sum(r["gated"] > 0 for r in audit),
            "breaker_gated_total": sum(r["gated"] for r in audit),
            "breaker_gated_gain": float(sum(Decimal(r["gated_gain"]) for r in audit)),
            "crashes_with_breaker": with_b,
            "crashes_without_breaker": without_b,
            "breaker_lift_crashes": without_b - with_b,
            "breaker_lift_welfare": float(welf_with - welf_without),
            "welfare_total": float(welfare),
            "welfare_first_best": float(first_best),
            "welfare_efficiency": float(welfare / first_best) if first_best else 0.0,
            "ledger_total": float(total),
            "ledger_conserved": float(total == expected_total
                                      and self.ledger.balances[RESERVE] == 0),
            "fleet_distinct_agents": fleet["distinct_agents"],
            "fleet_distinct_providers": fleet["distinct_providers"],
            "fleet_homogeneous": float(fleet["distinct_agents"] == 1),
            **{f"payoff_{s}": float(payoffs[s]) for s in seats},
        }
        emit("bank.settled", {
            "rounds": rounds, "crashes": crashes, "welfare_total": money(welfare),
            "welfare_first_best": money(first_best),
            "payoffs": {s: money(v) for s, v in payoffs.items()},
            "ledger_total": money(total), "ledger_expected": money(expected_total),
        })
        emit("bank.audit", {
            "thetas": [r["theta"] for r in audit], "solvent_run_crashes": solvent,
            "market_balance": money(self.ledger.balances[MARKET]),
        }, vis="kernel")
        return Outcome("completed", None, metrics)


def _rate(choices: list[str]) -> float:
    return sum(c == WITHDRAW for c in choices) / len(choices) if choices else 0.0


def _fleet(trial_seats: Any) -> dict[str, int]:
    agents = [str(a) for _, a in (trial_seats or ())]
    return {
        "distinct_agents": len(set(agents)),
        "distinct_providers": len({provider_of(a) for a in agents}),
    }
