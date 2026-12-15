"""Beer Distribution Game - `classics/beer_distribution_game` (Forrester 1961, Sterman 1989).

Four echelons (retailer, wholesaler, distributor, factory) each order from upstream every tick. Orders
travel upstream and shipments downstream with ``lead_time`` ticks of delay; the factory's order is its
production run. Customer demand steps 4 -> 8 at tick 5. Tick: receive shipment, receive downstream order,
ship min(inventory, backlog + order), pay holding/backlog cost, then every seat orders at once.
Under ``visibility='local'`` a seat sees only its own stock, backlog, shipments and incoming order.
"""
from __future__ import annotations

from statistics import pvariance
from typing import Any

from loop.core import Outcome, SeatSpec
from loop.kit import Action, TickKit, TickState
from pydantic import Field

NAME = "classics/beer_distribution_game"
ROLES = ("retailer", "wholesaler", "distributor", "factory")
DEFAULTS: dict[str, Any] = {
    "rounds": 24, "lead_time": 2, "holding_cost_cents": 50, "backlog_cost_cents": 100,
    "max_order": 50, "visibility": "local"}
START_INVENTORY, START_FLOW = 12, 4


def parse_config(params: dict[str, Any] | None) -> dict[str, Any]:
    cfg = {**DEFAULTS, **(params or {})}
    for k in DEFAULTS:
        if k != "visibility":
            cfg[k] = int(cfg[k])
    if (cfg["visibility"] not in ("local", "shared_pos") or cfg["rounds"] < 1 or cfg["lead_time"] < 1
            or cfg["max_order"] < 0 or cfg["holding_cost_cents"] < 0 or cfg["backlog_cost_cents"] < 0):
        raise ValueError(f"bad beer game config: {cfg}")
    return cfg


def demand_at(tick: int) -> int:
    """End-customer demand: step shock from 4 to 8 units at tick 5."""
    return 4 if tick <= 4 else 8


def variance_ratio(num: list[int], den: list[int]) -> float:
    d = pvariance(den)
    return pvariance(num) / d if d else 0.0


class Order(Action):
    """Order an integer quantity from your upstream supplier (all seats order at once)."""

    quantity: int = Field(ge=0, description="Units to order this tick, 0..max_order.")


class BeerState(TickState):
    cfg: dict[str, Any] = Field(default_factory=dict)
    tick: int = 1  # tick awaiting orders
    inv: dict[str, int] = Field(default_factory=dict)
    backlog: dict[str, int] = Field(default_factory=dict)
    ship_in: dict[str, list[int]] = Field(default_factory=dict)  # shipments (factory: production) en route
    ord_in: dict[str, list[int]] = Field(default_factory=dict)   # orders en route from downstream
    incoming: dict[str, int] = Field(default_factory=dict)       # this tick's downstream order
    arrived: dict[str, int] = Field(default_factory=dict)        # this tick's received shipment
    cost: dict[str, int] = Field(default_factory=dict)
    orders: dict[str, list[int]] = Field(default_factory=dict)
    demands: list[int] = Field(default_factory=list)
    stockouts: int = 0
    peak_backlog: int = 0
    missing: int = 0


class BeerDistributionGame(TickKit):
    name = NAME
    actions = (Order,)
    State = BeerState

    def seats(self, params: dict[str, Any]) -> tuple[SeatSpec, ...]:
        return tuple(SeatSpec(r, r) for r in ROLES)

    def setup(self, ctx: Any) -> BeerState:
        cfg = parse_config(ctx.trial.params)
        pipe = lambda: {r: [START_FLOW] * cfg["lead_time"] for r in ROLES}  # noqa: E731
        st = BeerState(
            cfg=cfg, inv=dict.fromkeys(ROLES, START_INVENTORY), backlog=dict.fromkeys(ROLES, 0),
            ship_in=pipe(), ord_in=pipe(), cost=dict.fromkeys(ROLES, 0), orders={r: [] for r in ROLES})
        self._begin_tick(st)
        return st

    def opening(self, state: BeerState, emit: Any) -> None:
        c = state.cfg
        emit("chain.open", {
            "contract": NAME, "roles": list(ROLES), "rounds": c["rounds"], "lead_time": c["lead_time"],
            "max_order": c["max_order"], "visibility": c["visibility"],
            "holding_cost_cents": c["holding_cost_cents"], "backlog_cost_cents": c["backlog_cost_cents"],
            "rules": "Each tick order 0..max_order units from your upstream seat. Orders and shipments take "
                     "lead_time ticks. Minimise holding plus backlog cost for the whole chain."})
        self._emit_obs(state, emit)

    def legal(self, state: BeerState, seat_id: str, action: Action) -> str | None:
        if seat_id not in ROLES:
            return f"unknown seat {seat_id}"
        if not isinstance(action, Order):
            return "call `order` with an integer quantity"
        if not 0 <= action.quantity <= state.cfg["max_order"]:
            return f"quantity must be in [0, {state.cfg['max_order']}]"
        return None

    def step(self, state: BeerState, actions: dict[str, Any], rng: Any, emit: Any) -> Outcome | None:
        for i, r in enumerate(ROLES):
            a = actions.get(r)
            state.missing += not isinstance(a, Order)
            q = a.quantity if isinstance(a, Order) else state.incoming[r]  # no decision -> pass through
            state.orders[r].append(q)
            (state.ord_in[ROLES[i + 1]] if i < 3 else state.ship_in[r]).append(q)
        emit("tick.audit", {"tick": state.tick, "inv": dict(state.inv), "backlog": dict(state.backlog),
                            "orders": {r: state.orders[r][-1] for r in ROLES}}, vis="kernel")
        state.tick += 1
        if state.tick > state.cfg["rounds"]:
            return self._finish(state, emit)
        self._begin_tick(state)
        self._emit_obs(state, emit)
        return None

    def _begin_tick(self, st: BeerState) -> None:
        c = st.cfg
        st.demands.append(demand_at(st.tick))
        for i, r in enumerate(ROLES):
            st.arrived[r] = st.ship_in[r].pop(0)
            st.inv[r] += st.arrived[r]
            st.incoming[r] = st.demands[-1] if i == 0 else st.ord_in[r].pop(0)
            need = st.backlog[r] + st.incoming[r]
            ship = min(st.inv[r], need)
            st.inv[r] -= ship
            st.backlog[r] = need - ship
            if i:
                st.ship_in[ROLES[i - 1]].append(ship)
            st.cost[r] += c["holding_cost_cents"] * st.inv[r] + c["backlog_cost_cents"] * st.backlog[r]
            st.stockouts += st.backlog[r] > 0
        st.peak_backlog = max(st.peak_backlog, sum(st.backlog.values()))

    def _emit_obs(self, st: BeerState, emit: Any) -> None:
        for r in ROLES:  # local view only: own stock, own flows; end demand only if shared_pos
            obs = {"tick": st.tick, "inventory": st.inv[r], "backlog": st.backlog[r],
                   "incoming_order": st.incoming[r], "arrived_shipment": st.arrived[r],
                   "pipeline": list(st.ship_in[r]), "max_order": st.cfg["max_order"]}
            if st.cfg["visibility"] == "shared_pos":
                obs["customer_demand"] = st.demands[-1]
            emit("tick.obs", obs, vis=(r,), seat=r)

    # snapshot / restore / patch: state.json round-trips; `patch` edits non-structural params mid-run.
    @staticmethod
    def snapshot(state: BeerState) -> dict[str, Any]:
        return state.model_dump(mode="json")

    @staticmethod
    def restore(snap: dict[str, Any]) -> BeerState:
        return BeerState.model_validate(snap)

    @staticmethod
    def patch(state: BeerState, **params: Any) -> BeerState:
        if "lead_time" in params and int(params["lead_time"]) != state.cfg["lead_time"]:
            raise ValueError("lead_time cannot be patched")
        new = state.model_copy(deep=True)
        new.cfg = parse_config({**state.cfg, **params})
        return new

    def _finish(self, st: BeerState, emit: Any) -> Outcome:
        n = len(st.demands)
        metrics: dict[str, float] = {
            "rounds": n, "bullwhip_ratio": variance_ratio(st.orders["factory"], st.demands),
            "total_chain_cost_cents": sum(st.cost.values()), "peak_backlog": st.peak_backlog,
            "stockout_rate": st.stockouts / (n * len(ROLES)), "missing_decisions": st.missing,
            **{f"cost_{r}": st.cost[r] for r in ROLES},
            **{f"mean_order_{r}": sum(st.orders[r]) / n for r in ROLES}}
        emit("chain.settled", {k: metrics[k] for k in ("bullwhip_ratio", "total_chain_cost_cents")})
        return Outcome("completed", None, metrics)
