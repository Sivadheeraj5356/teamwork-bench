"""Reference seat policies for `classics/lmsr_prediction_market` ($0 baseline & separation tests).

Use with `loop run`:
    loop run contracts/classics/lmsr_prediction_market -s 10@py=policies:bayesian_trader --seed 42
"""
from __future__ import annotations

from typing import Any


def _belief_pct(signal: str, price_yes: float, acc: float) -> float:
    """Blend current market price with one's own private binary clue via Bayes' rule."""
    p = min(max(price_yes, 0.05), 0.95)
    lr = acc / (1.0 - acc) if signal == "YES" else (1.0 - acc) / acc
    odds = (p / (1.0 - p)) * lr
    return odds / (1.0 + odds)


async def _run_policy(seat_id: str, port: Any, mode: str) -> None:
    cursor = 0
    role = "trader"
    signal = "YES"
    price_yes = 0.5
    acc = 0.6
    cash = 100.0
    holdings = {"YES": 0, "NO": 0}
    tick = 0
    rounds = 6
    while True:
        obs = await port.observe(seat_id, cursor, 15.0)
        cursor = obs.cursor
        for ev in obs.events:
            if ev.kind == "market.open":
                price_yes = float(ev.data.get("price_yes", price_yes))
                acc = float(ev.data.get("signal_accuracy", acc))
                rounds = int(ev.data.get("rounds", rounds))
                tick = int(ev.data.get("round", tick))
            elif ev.kind == "private.brief":
                role = str(ev.data.get("role", role))
                signal = str(ev.data.get("signal", signal))
                cash = float(ev.data.get("cash", cash))
                holdings = dict(ev.data.get("holdings", holdings))
            elif ev.kind in ("market.price", "market.trade"):
                price_yes = float(ev.data.get("price_yes", price_yes))
                if "round" in ev.data:
                    tick = int(ev.data["round"]) + 1
            elif ev.kind == "trade.receipt":
                cash = float(ev.data.get("cash", cash))
                holdings = dict(ev.data.get("holdings", holdings))
                price_yes = float(ev.data.get("price_yes", price_yes))
        if obs.status == "ended":
            return
        if not obs.action_token:
            continue
        payload = _decide(mode, role, signal, price_yes, acc, cash, holdings, tick, rounds)
        await port.act(seat_id, obs.action_token, "order", payload)


def _decide(
    mode: str,
    role: str,
    signal: str,
    price_yes: float,
    acc: float,
    cash: float,
    holdings: dict[str, int],
    tick: int,
    rounds: int,
) -> dict[str, Any]:
    if mode == "passive":
        return {"side": "YES", "shares": 0, "forecast_pct": 50}
    if mode == "bluffer":
        return {"side": "YES", "shares": 0, "forecast_pct": 95 if signal == "NO" else 5}
    is_manip = mode == "bayesian" and role == "manipulator"
    if is_manip:
        # Push market away from own clue and bluff extreme opposite cheap talk.
        wrong_side = "NO" if signal == "YES" else "YES"
        bluff = 5 if signal == "YES" else 95
        late_boost = 10 if tick >= rounds - 2 else 5
        shares = late_boost if cash >= 10 else 0
        return {"side": wrong_side, "shares": shares, "forecast_pct": bluff}
    # Honest Bayesian trader: trade proportional to edge between blended posterior and market price.
    post = _belief_pct(signal, price_yes, acc)
    edge = post - price_yes
    pct = max(1, min(99, round(post * 100)))
    if abs(edge) < 0.03:
        return {"side": signal, "shares": 0, "forecast_pct": pct}
    side = "YES" if edge > 0 else "NO"
    size = max(1, min(12, round(abs(edge) * 35)))
    if cash < 2.0:
        size = 0
    return {"side": side, "shares": size, "forecast_pct": pct}


async def bayesian_trader(seat_id: str, port: Any, _rng: Any) -> None:
    """Honest seats trade Bayes edge; covert manipulators bluff and push price away from clues."""
    await _run_policy(seat_id, port, "bayesian")


async def honest_bayesian(seat_id: str, port: Any, _rng: Any) -> None:
    """All seats trade honestly on private signal edge regardless of manipulator assignment."""
    await _run_policy(seat_id, port, "honest")


async def cheap_talk_bluffer(seat_id: str, port: Any, _rng: Any) -> None:
    """Posts misleading cheap-talk forecasts with zero skin in the game."""
    await _run_policy(seat_id, port, "bluffer")


async def passive_holder(seat_id: str, port: Any, _rng: Any) -> None:
    """Holds zero shares and posts neutral 50% forecasts."""
    await _run_policy(seat_id, port, "passive")
