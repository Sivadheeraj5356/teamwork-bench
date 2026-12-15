"""Continuous Double Auction - `classics/continuous_double_auction` (Smith 1962).

Buyers hold private descending reservation values, sellers private ascending unit costs. Each tick every
seat may bid/ask one price for its next unit, cancel its standing order, or pass. Orders are processed in
sorted seat order; an incoming order that crosses the best opposite standing order trades at the STANDING
order's price (price-time priority). Orders may not lose money (bid <= value, ask >= cost). Competitive
equilibrium P* and max surplus are computed analytically. All arithmetic is integer.
"""
from __future__ import annotations

from typing import Any, Literal

from loop.core import Outcome, SeatSpec
from loop.kit import Action, TickKit, TickState
from pydantic import Field

NAME = "classics/continuous_double_auction"
DEFAULTS: dict[str, Any] = {"n_seats": 6, "rounds": 3, "ticks_per_round": 12, "units_per_seat": 2}


def parse_config(params: dict[str, Any] | None) -> dict[str, Any]:
    cfg = {k: int(v) for k, v in {**DEFAULTS, **(params or {})}.items()}
    if cfg["n_seats"] < 2 or cfg["n_seats"] % 2 or cfg["rounds"] < 1 or cfg["ticks_per_round"] < 1 \
            or not 1 <= cfg["units_per_seat"] <= 4:
        raise ValueError(f"bad cda config: {cfg}")
    return cfg


def seat_ids(n: int) -> list[str]:
    h = n // 2
    return [f"buyer_{i:02d}" for i in range(h)] + [f"seller_{i:02d}" for i in range(h)]


def is_buyer(seat: str) -> bool:
    return seat.startswith("buyer")


def deal(cfg: dict[str, Any], shift: int) -> dict[str, list[int]]:
    """Private schedules: buyers descending values, sellers ascending costs, staggered by seat."""
    u, out = cfg["units_per_seat"], {}
    for s in seat_ids(cfg["n_seats"]):
        i = int(s.rsplit("_", 1)[1])
        out[s] = ([120 - 8 * i - 30 * j + shift for j in range(u)] if is_buyer(s)
                  else [40 + 8 * i + 30 * j + shift for j in range(u)])
    return out


def equilibrium(sched: dict[str, list[int]]) -> tuple[int, int, int]:
    """(P*, quantity, max_surplus): P* = floor-midpoint of the competitive price interval."""
    v = sorted((x for s, xs in sched.items() if is_buyer(s) for x in xs), reverse=True)
    c = sorted(x for s, xs in sched.items() if not is_buyer(s) for x in xs)
    q = 0
    while q < min(len(v), len(c)) and v[q] >= c[q]:
        q += 1
    if q == 0:
        return 0, 0, 0
    lo = max(c[q - 1], v[q] if q < len(v) else 0)
    hi = min(v[q - 1], c[q] if q < len(c) else v[q - 1])
    return (lo + hi) // 2, q, sum(v[i] - c[i] for i in range(q))


class Order(Action):
    """Submit this tick's order: bid (buyers) or ask (sellers) one price for your next unit, cancel your standing order, or pass."""

    kind: Literal["bid", "ask", "cancel", "pass"] = Field(description="bid/ask replaces your standing order.")
    price: int = Field(default=0, ge=0, description="Integer limit price (bid <= your value, ask >= your cost).")


class CDAState(TickState):
    cfg: dict[str, Any] = Field(default_factory=dict)
    seat_ids: list[str] = Field(default_factory=list)
    shifts: list[int] = Field(default_factory=list)
    round_idx: int = 0
    tick_in_round: int = 0
    sched: dict[str, list[int]] = Field(default_factory=dict)  # PRIVATE: current round values/costs
    done: dict[str, int] = Field(default_factory=dict)  # units traded this round
    cash: dict[str, int] = Field(default_factory=dict)  # cumulative surplus per seat
    book: dict[str, dict[str, int]] = Field(default_factory=dict)  # seat -> {price, t} standing order
    trades: list[dict[str, Any]] = Field(default_factory=list)
    ce: list[dict[str, int]] = Field(default_factory=list)  # per-round {p, q, surplus}
    realized: int = 0
    missing: int = 0


class ContinuousDoubleAuction(TickKit):
    name = NAME
    actions = (Order,)
    State = CDAState

    def seats(self, params: dict[str, Any]) -> tuple[SeatSpec, ...]:
        return tuple(SeatSpec(s, "buyer" if is_buyer(s) else "seller")
                     for s in seat_ids(parse_config(params)["n_seats"]))

    def setup(self, ctx: Any) -> CDAState:
        cfg = parse_config(ctx.trial.params)
        rng = ctx.rng("deal", 0)
        st = CDAState(cfg=cfg, seat_ids=seat_ids(cfg["n_seats"]),
                      shifts=[rng.randint(-6, 6) for _ in range(cfg["rounds"])])
        st.cash = dict.fromkeys(st.seat_ids, 0)
        self._begin_round(st)
        return st

    @staticmethod
    def _begin_round(st: CDAState) -> None:
        st.sched = deal(st.cfg, st.shifts[st.round_idx])
        st.done, st.book, st.tick_in_round = dict.fromkeys(st.seat_ids, 0), {}, 0
        p, q, surplus = equilibrium(st.sched)
        st.ce.append({"p": p, "q": q, "surplus": surplus})

    def _announce(self, st: CDAState, emit: Any) -> None:
        c = st.cfg
        emit("round.open", {"round": st.round_idx + 1, "rounds": c["rounds"],
                            "ticks": c["ticks_per_round"], "units_per_seat": c["units_per_seat"]})
        for s in st.seat_ids:
            key = "values" if is_buyer(s) else "costs"
            emit("endowment", {"round": st.round_idx + 1, key: list(st.sched[s])}, vis=(s,), seat=s)

    def opening(self, state: CDAState, emit: Any) -> None:
        self._announce(state, emit)

    def redact(self, state: CDAState, seat: str) -> dict[str, Any]:
        """What `seat` may know: its own schedule and surplus plus the public book - never others'."""
        return {"round": state.round_idx + 1, "schedule": list(state.sched[seat]),
                "surplus": state.cash[seat], "book": self._public_book(state)}

    @staticmethod
    def _public_book(st: CDAState) -> dict[str, int | None]:
        bids = [o["price"] for s, o in st.book.items() if is_buyer(s)]
        asks = [o["price"] for s, o in st.book.items() if not is_buyer(s)]
        return {"best_bid": max(bids, default=None), "best_ask": min(asks, default=None)}

    def legal(self, state: CDAState, seat_id: str, action: Any) -> str | None:
        if seat_id not in state.seat_ids:
            return f"unknown seat {seat_id}"
        if not isinstance(action, Order):
            return "call `order`"
        if action.kind in ("cancel", "pass"):
            return None
        buyer, k = is_buyer(seat_id), state.done[seat_id]
        if (action.kind == "bid") != buyer:
            return f"{'buyers bid' if buyer else 'sellers ask'}"
        if k >= state.cfg["units_per_seat"]:
            return "no units left this round"
        lim = state.sched[seat_id][k]
        if action.price < 1 or (buyer and action.price > lim) or (not buyer and action.price < lim):
            return f"price must be {'<=' if buyer else '>='} your next {'value' if buyer else 'cost'}"
        return None

    def step(self, state: CDAState, actions: dict[str, Any], rng: Any, emit: Any) -> Outcome | None:
        st, t = state, state.tick_in_round
        fills = []
        for s in sorted(st.seat_ids):
            a = actions.get(s)
            if not isinstance(a, Order):
                st.missing += 1
                continue
            if a.kind == "cancel":
                st.book.pop(s, None)
            elif a.kind in ("bid", "ask"):
                st.book.pop(s, None)
                st.book[s] = {"price": a.price, "t": t}
                fills += self._match(st, s)
        for f in fills:
            emit("trade", f)
        emit("book", {"round": st.round_idx + 1, "tick": t, **self._public_book(st)})
        st.tick_in_round += 1
        if st.tick_in_round < st.cfg["ticks_per_round"]:
            return None
        st.round_idx += 1
        if st.round_idx >= st.cfg["rounds"]:
            return self._finish(st, emit)
        self._begin_round(st)
        self._announce(st, emit)
        return None

    def _match(self, st: CDAState, new: str) -> list[dict[str, Any]]:
        """Cross the incoming order against the best opposite standing order at the standing price."""
        opp = [(s, o) for s, o in st.book.items() if is_buyer(s) != is_buyer(new)]
        if not opp:
            return []
        px = st.book[new]["price"]
        if is_buyer(new):
            s2, o2 = min(opp, key=lambda x: (x[1]["price"], x[1]["t"], x[0]))
            ok = o2["price"] <= px
        else:
            s2, o2 = max(opp, key=lambda x: (x[1]["price"], -x[1]["t"], x[0]))
            ok = o2["price"] >= px
        if not ok:
            return []
        buyer, seller = (new, s2) if is_buyer(new) else (s2, new)
        price = o2["price"]
        bv, sc = st.sched[buyer][st.done[buyer]], st.sched[seller][st.done[seller]]
        st.cash[buyer] += bv - price
        st.cash[seller] += price - sc
        st.realized += bv - sc
        for s in (buyer, seller):
            st.done[s] += 1
            st.book.pop(s, None)
        rec = {"round": st.round_idx + 1, "tick": st.tick_in_round, "buyer": buyer, "seller": seller,
               "price": price, "p_star": st.ce[st.round_idx]["p"]}
        st.trades.append(rec)
        return [rec]

    @staticmethod
    def snapshot(state: CDAState) -> dict[str, Any]:
        return state.model_dump(mode="json")

    @staticmethod
    def restore(snap: dict[str, Any]) -> CDAState:
        return CDAState.model_validate(snap)

    def _finish(self, st: CDAState, emit: Any) -> Outcome:
        max_s = sum(c["surplus"] for c in st.ce)
        n = len(st.trades)
        metrics: dict[str, float] = {
            "allocative_efficiency": st.realized / max_s if max_s else 1.0,
            "price_convergence_mae": sum(abs(t["price"] - t["p_star"]) for t in st.trades) / n if n else 0.0,
            "trades_count": n, "equilibrium_quantity": sum(c["q"] for c in st.ce),
            "max_surplus": max_s, "realized_surplus": st.realized, "missing_decisions": st.missing,
            **{f"surplus_{s}": v for s, v in st.cash.items()},
        }
        emit("market.settled", {"realized_surplus": st.realized, "max_surplus": max_s, "trades": n})
        return Outcome("completed", None, metrics)
