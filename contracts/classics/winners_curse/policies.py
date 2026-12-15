"""Zero-cost scripted bidder policies for `loop run -s N@py=policies:<fn>`.

Each policy is an async seat loop over the `SeatPort` handed to `py=` seats
(`observe(seat, cursor, timeout_s)` -> ObsBatch, `act(seat, action_token, name, payload)`).
They only read events visible to their own seat lens: the public rules/round events plus the
seat's private `signal`.

* ``naive_signal_bidder`` — bids its signal (assumes V = s): wins exactly when its noise is the
  largest, so it systematically overpays (the winner's curse).
* ``bne_shader``          — bids the analytical interior BNE (`auction_core.bne_bid_anywhere`):
  Kagel-Levin first-price shading or Milgrom-Weber second-price shading for the round's bidder count.
* ``conservative_bidder`` — bids ``signal - delta``, the lowest value consistent with its signal:
  a first-price winner can never lose money.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from auction_core import FIRST_PRICE, bne_bid_anywhere, conservative_bid, parse_config

Rule = Callable[[int, int, Any], int]  # (signal, n_bidders, cfg) -> bid cents


async def _seat_loop(seat: str, port: Any, rule: Rule) -> None:
    cursor = 0
    cfg = None
    n_bidders = 0
    signal: int | None = None  # persists across batches: the signal arrives before the tick
    while True:
        batch = await port.observe(seat, cursor, timeout_s=30.0)
        cursor = batch.cursor
        for ev in batch.events:
            if ev.kind == "auction.open":
                d = ev.data
                cfg = parse_config({
                    "n_seats": d["n_seats"], "rounds": d["rounds"], "v_min": d["v_min"],
                    "v_max": d["v_max"], "delta": d["delta"], "auction_format": d["auction_format"],
                    "start_wallet": d["start_wallet"], "max_bid": d["max_bid"]})
                n_bidders = d["n_seats"]
            elif ev.kind == "round.open":
                n_bidders = ev.data["n_bidders"]
            elif ev.kind == "signal":
                signal = int(ev.data["signal"])
        if batch.status not in ("waiting", "ready"):
            return
        if batch.status == "ready" and batch.action_token and signal is not None and cfg is not None:
            bid = max(0, min(cfg.max_bid, rule(signal, n_bidders, cfg)))
            await port.act(seat, batch.action_token, "bid", {"amount_cents": bid})


async def naive_signal_bidder(seat: str, port: Any, rng: Any) -> None:
    await _seat_loop(seat, port, lambda s, n, cfg: s)


async def bne_shader(seat: str, port: Any, rng: Any) -> None:
    await _seat_loop(seat, port, lambda s, n, cfg: bne_bid_anywhere(s, n, cfg))


async def conservative_bidder(seat: str, port: Any, rng: Any) -> None:
    await _seat_loop(seat, port, lambda s, n, cfg: conservative_bid(s, cfg))


__all__ = ["FIRST_PRICE", "bne_shader", "conservative_bidder", "naive_signal_bidder"]
