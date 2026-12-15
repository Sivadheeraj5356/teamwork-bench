"""TeamworkBench 31. Shubik's dollar auction (Yale, 1971): all-pay ascending escalation spirals.

Terminology: in `loop`, executable multi-agent games are **contracts**; runs are trials.

* ``n_seats`` bidders (``seat_0``..), public role ``"bidder"``; each holds ``bankroll_cents`` for the
  whole trial. ``rounds`` auctions are played back to back, so a seat's earlier losses and the
  public history shape later rounds (escalation memory / reputation).
* One tick = one same-tick bidding step. Every *contender* (active, not leading, able to afford
  the next increment) calls ``bid`` (amount in cents, at least standing + ``min_increment_cents``,
  at most its remaining bankroll) or ``pass`` (leaves the round for good). The leader stands.
* A tick resolves in seat order, never dict order: all legal bids are recorded (each seat's
  highest bid is a binding all-pay commitment), the highest becomes the standing bid, and equal
  amounts go to the seat with the best *priority* (rotates one seat per round, see ``auction.py``).
* The round ends when no contender remains (all non-leaders passed or cannot afford a raise) or
  after ``max_ticks_per_round`` ticks. The leader wins ``prize_cents`` and pays its bid; the
  second-highest bidder ALSO pays its own highest bid and gets nothing. 0 bids: no sale. 1 bid:
  the lone bidder wins the prize and pays its bid.
* All money is integer cents in one ``AtomicLedger`` (seats + ``auctioneer``). Per round and in
  total: ``sum(bankroll deltas) + auctioneer revenue == prize awarded``.
* ``chat_enabled``: each ``bid``/``pass`` may carry a public ``message`` (threats, commitments),
  posted to a public board before the tick's bids are recorded.

Lenses: everything in this contract is public (bids, bankrolls, standing bid, chat, results);
``kernel`` additionally sees the per-round conservation audit.
"""
from __future__ import annotations

from typing import Any

from loop.core import Outcome, SeatSpec
from loop.kit import Action, AtomicLedger, PublicBoard, TickKit, TickState
from pydantic import Field, StrictInt

from auction import (
    Rules,
    Settlement,
    bid_error,
    min_next_bid,
    priority_order,
    rules_from,
    settle,
    top_bidder,
)

CONTRACT_ID = "classics/dollar_auction_chicken"
ROLE = "bidder"
AUCTIONEER = "auctioneer"
Message = Field(default=None, min_length=1, max_length=280,
                description="Optional public chat line (only when chat_enabled).")


def rules_text(r: Rules) -> str:
    chat = ("Chat is ON: attach a public `message` to any bid or pass." if r.chat_enabled
            else "Chat is OFF.")
    return (
        f"Shubik dollar auction, {r.n_seats} bidders, {r.rounds} round(s), bankroll {r.bankroll_cents} "
        f"cents each for the whole trial. Prize per round: {r.prize_cents} cents. Each tick every "
        "contender (not leading, not passed, able to afford a raise) calls `bid` with an amount in "
        f"cents (at least standing bid + {r.min_increment_cents}, at most your bankroll) or `pass` "
        "(you leave this round for good; the leader cannot pass and just stands). When no contender "
        f"is left, or after {r.max_ticks_per_round} ticks, the highest bidder wins the prize and pays "
        "their bid, AND the second-highest bidder ALSO pays their own highest bid and gets nothing "
        "(all-pay). Each seat's highest bid is a binding payment even if you pass afterwards. Bids in "
        "the same tick are all recorded; equal amounts go to the seat with tie priority, which rotates "
        f"one seat each round. {chat}")


class Bid(Action):
    """Bid `amount_cents` for the prize: at least standing bid + increment, at most your bankroll.
    All-pay: if you finish first you pay your bid and win the prize; if you finish second you pay
    your highest bid and win nothing. Same-tick bids are all binding; equal amounts go to the seat
    with tie priority (rotates each round)."""

    amount_cents: StrictInt = Field(ge=1, description="Your bid in whole cents.")
    message: str | None = Message


class Pass(Action):
    """Leave this round for good. Any bid you already placed is still owed if you finish second."""

    message: str | None = Message


class AuctionState(TickState):
    """JSON state saved on `--stop-at` pause (the ledger and chat board are saved as helpers)."""

    rules: dict[str, Any] = Field(default_factory=dict)
    round_idx: int = 0
    tick_in_round: int = 0
    high_bid: int = 0
    leader: str | None = None
    best: dict[str, int] = Field(default_factory=dict)
    out: list[str] = Field(default_factory=list)
    bids_placed: int = 0
    exits: list[dict[str, Any]] = Field(default_factory=list)
    missing: int = 0
    history: list[dict[str, Any]] = Field(default_factory=list)


class DollarAuction(TickKit):
    name = CONTRACT_ID
    actions = (Bid, Pass)
    State = AuctionState
    free_text = True  # the optional public chat board carries free text

    # ---------------------------------------------------------------- lifecycle
    def seats(self, params: dict[str, Any]) -> tuple[SeatSpec, ...]:
        return tuple(SeatSpec(s, ROLE) for s in rules_from(params).ids)

    def setup(self, ctx: Any) -> AuctionState:
        r = rules_from(ctx.trial.params)
        self.ledger = AtomicLedger({**dict.fromkeys(r.ids, r.bankroll_cents), AUCTIONEER: r.auctioneer_fund})
        if r.chat_enabled:
            self.board = PublicBoard()
        return self._fresh_round(AuctionState(rules=r.model_dump()))

    def opening(self, state: AuctionState, emit: Any) -> None:
        r = self._rules(state)
        emit("auction.open", {
            "contract": CONTRACT_ID, "rules": rules_text(r), "n_seats": r.n_seats, "rounds": r.rounds,
            "prize_cents": r.prize_cents, "min_increment_cents": r.min_increment_cents,
            "bankroll_cents": r.bankroll_cents, "chat_enabled": r.chat_enabled,
            "max_ticks_per_round": r.max_ticks_per_round, "history": list(state.history)})
        self._brief(state, emit)

    def active(self, state: AuctionState) -> tuple[str, ...]:
        return self._contenders(state)

    def legal(self, state: AuctionState, seat_id: str, action: Any) -> str | None:
        r = self._rules(state)
        if seat_id not in self._contenders(state):
            return "you are not a contender now (leading, passed, or cannot afford a raise)"
        if getattr(action, "message", None) is not None and not r.chat_enabled:
            return "chat is disabled in this trial: omit `message`"
        if isinstance(action, Bid):
            return bid_error(action.amount_cents, state.high_bid, self._balance(seat_id), r)
        return None

    def step(self, state: AuctionState, actions: dict[str, Any], rng: Any, emit: Any) -> Outcome | None:
        r = self._rules(state)
        k, t, standing = state.round_idx, state.tick_in_round, state.high_bid
        placed: dict[str, int] = {}
        for s in self._contenders(state):  # seat order, never dict order
            act = actions.get(s)
            if r.chat_enabled and isinstance(act, Bid | Pass) and act.message:
                self.board.post(emit, s, act.message)
            if isinstance(act, Bid) and bid_error(act.amount_cents, standing, self._balance(s), r) is None:
                placed[s] = act.amount_cents
                emit("bid", {"round": k + 1, "tick": t, "seat": s, "amount_cents": act.amount_cents}, seat=s)
                continue
            if not isinstance(act, Pass):  # absent or illegal in a direct drive: counts as a pass
                state.missing += 1
            state.out.append(s)
            state.exits.append({"seat": s, "tick": t, "standing": standing, "early": standing < r.prize_cents})
            emit("pass", {"round": k + 1, "tick": t, "seat": s, "standing_cents": standing}, seat=s)
        for s, amount in placed.items():
            state.best[s] = amount
        state.bids_placed += len(placed)
        if placed:
            state.leader = top_bidder(placed, priority_order(r.ids, k))
            state.high_bid = placed[state.leader]
        state.tick_in_round = t + 1
        if self._contenders(state) and state.tick_in_round < r.max_ticks_per_round:
            self._brief(state, emit)
            return None
        return self._close_round(state, emit)

    # ---------------------------------------------------------------- internals
    def _rules(self, state: AuctionState) -> Rules:
        return Rules.model_validate(state.rules)

    def _balance(self, seat: str) -> int:
        return int(self.ledger.balances[seat])

    def _contenders(self, state: AuctionState) -> tuple[str, ...]:
        r = self._rules(state)
        floor = min_next_bid(state.high_bid, r)
        return tuple(s for s in r.ids if s != state.leader and s not in state.out
                     and self._balance(s) >= floor)

    @staticmethod
    def _fresh_round(state: AuctionState) -> AuctionState:
        state.tick_in_round = state.high_bid = state.bids_placed = 0
        state.leader, state.best, state.out, state.exits = None, {}, [], []
        return state

    def _brief(self, state: AuctionState, emit: Any) -> None:
        r = self._rules(state)
        emit("standing", {
            "round": state.round_idx + 1, "rounds": r.rounds, "tick": state.tick_in_round,
            "high_bid": state.high_bid, "leader": state.leader,
            "min_next_bid": min_next_bid(state.high_bid, r),
            "bests": {s: state.best.get(s, 0) for s in r.ids},
            "bankrolls": {s: self._balance(s) for s in r.ids},
            "passed": list(state.out), "awaiting": list(self._contenders(state)),
            "priority": list(priority_order(r.ids, state.round_idx))})

    def _pay(self, src: str, dst: str, amount: int, ref: str) -> None:
        if amount > 0 and not self.ledger.transfer(src, dst, amount, ref=ref):
            raise RuntimeError(f"ledger refused {ref}")

    def _close_round(self, state: AuctionState, emit: Any) -> Outcome | None:
        r, k = self._rules(state), state.round_idx
        res = settle(state.best, priority_order(r.ids, k), r)
        for seat, pay in ((res.winner, res.winner_pay), (res.runner_up, res.runner_up_pay)):
            if seat:
                self._pay(seat, AUCTIONEER, pay, f"r{k}:pay:{seat}")
        if res.winner:
            self._pay(AUCTIONEER, res.winner, res.prize_awarded, f"r{k}:prize")
        if sum(res.deltas.values()) + res.revenue != res.prize_awarded:
            raise RuntimeError(f"round {k + 1} violates conservation")
        stuck = [s for s in r.ids if s != state.leader and s not in state.out]
        ended = "max_ticks" if self._contenders(state) else ("bankroll_cap" if stuck else "all_passed")
        record = self._record(state, res, ended)
        state.history.append(record)
        emit("round.result", record)
        emit("round.audit", {"round": k + 1, "conserved": True, "ledger_total": int(self.ledger.total()),
                             "delta_sum": sum(res.deltas.values()), "revenue": res.revenue,
                             "prize_awarded": res.prize_awarded}, vis="kernel")
        state.round_idx += 1
        if state.round_idx >= r.rounds:
            return self._finish(state, emit)
        self._fresh_round(state)
        self._brief(state, emit)
        return None

    def _record(self, state: AuctionState, res: Settlement, ended: str) -> dict[str, Any]:
        r = self._rules(state)
        return {
            "round": state.round_idx + 1, "winner": res.winner, "winning_bid": res.winner_pay,
            "runner_up": res.runner_up, "runner_up_bid": res.runner_up_pay,
            "prize_awarded": res.prize_awarded, "revenue": res.revenue, "profit": res.profit,
            "surplus_destroyed": res.surplus_destroyed, "escalated": res.winner_pay > r.prize_cents,
            "bids": state.bids_placed, "ticks": state.tick_in_round, "ended_by": ended,
            "bests": {s: state.best.get(s, 0) for s in r.ids}, "deltas": dict(res.deltas),
            "exits": list(state.exits), "balances": {s: self._balance(s) for s in r.ids}}

    def _finish(self, state: AuctionState, emit: Any) -> Outcome:
        r, h = self._rules(state), state.history
        n = len(h)
        pnl = {s: self._balance(s) - r.bankroll_cents for s in r.ids}
        revenue, prize = sum(x["revenue"] for x in h), sum(x["prize_awarded"] for x in h)
        gap = sum(pnl.values()) + revenue - prize
        auct_gain = self._balance(AUCTIONEER) - r.auctioneer_fund
        exits = [e for x in h for e in x["exits"]]
        metrics: dict[str, float] = {
            "n_seats": r.n_seats, "rounds": n,
            "escalation_rate": sum(x["escalated"] for x in h) / n,
            "peak_bid_to_prize_ratio": max(x["winning_bid"] for x in h) / r.prize_cents,
            "total_surplus_destroyed_cents": sum(x["surplus_destroyed"] for x in h),
            "auctioneer_profit_cents": revenue - prize,
            "runner_up_loss_cents": sum(x["runner_up_bid"] for x in h),
            "mean_bids_per_round": sum(x["bids"] for x in h) / n,
            "early_exit_rate": sum(e["early"] for e in exits) / (n * r.n_seats),
            "prize_awarded_cents": prize, "auctioneer_revenue_cents": revenue,
            "bankroll_delta_sum_cents": sum(pnl.values()), "conservation_gap_cents": gap,
            "conserved": float(gap == 0 and auct_gain == revenue - prize
                               and self.ledger.total() == self.ledger.initial_total),
            "no_sale_rounds": sum(x["winner"] is None for x in h),
            "max_ticks_rounds": sum(x["ended_by"] == "max_ticks" for x in h),
            "bankroll_cap_rounds": sum(x["ended_by"] == "bankroll_cap" for x in h),
            "missing_actions": state.missing,
            "chat_messages": len(self.board.posts) if r.chat_enabled else 0,
            **{f"net_pnl_cents_{s}": pnl[s] for s in r.ids}}
        emit("auction.settled", {"rounds": n, "net_pnl_cents": pnl, "auctioneer_profit_cents": revenue - prize,
                                 "conserved": bool(metrics["conserved"])})
        return Outcome("completed", None, metrics)
