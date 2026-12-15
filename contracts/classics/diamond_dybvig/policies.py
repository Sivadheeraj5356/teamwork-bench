"""Zero-cost scripted depositor policies for `loop run -s N@py=policies:<fn>`.

Each policy is an async seat loop over the `SeatPort` handed to `py=` seats
(`observe(seat, cursor, timeout_s)` -> ObsBatch, `act(seat, action_token, name, payload)`).
They only ever read events visible to their own seat lens (public + `vis=(seat,)`).

* ``naive``      — withdraw iff own signal < 0.30 (the solvency line: "is the bank solvent?").
* ``global_game``— withdraw iff own signal < 0.78, the symmetric Morris–Shin cutoff for the default
  payoffs (Monte-Carlo indifference point of stay vs withdraw at signal == cutoff, 15 seats).
* ``herder``     — global_game cutoff, but panics (withdraws) after any public collapse. Its memory
  is rebuilt from `bank.open["history"]`, so a `--from` resume behaves exactly like an
  uninterrupted run.
* ``loyal``      — always stays.   * ``runner`` — always withdraws.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

Decision = Callable[[dict[str, Any]], str]


async def _seat_loop(seat: str, port: Any, decide: Decision) -> None:
    cursor = 0
    mem: dict[str, Any] = {"signal": None, "collapses": 0, "last_collapsed": False}
    while True:
        batch = await port.observe(seat, cursor, timeout_s=30.0)
        cursor = batch.cursor
        for ev in batch.events:
            if ev.kind == "signal":
                mem["signal"] = float(ev.data["signal"])
            elif ev.kind == "bank.open":  # on `--from` the past rounds arrive only as history
                past = ev.data.get("history") or []
                mem["collapses"] = sum(bool(r["collapsed"]) for r in past)
                mem["last_collapsed"] = bool(past and past[-1]["collapsed"])
            elif ev.kind == "round.result":
                mem["last_collapsed"] = bool(ev.data["collapsed"])
                mem["collapses"] += int(ev.data["collapsed"])
        if batch.status not in ("waiting", "ready"):
            return
        if batch.status == "ready" and batch.action_token:
            await port.act(seat, batch.action_token, "decide", {"choice": decide(mem)})


def _cutoff(c: float) -> Decision:
    return lambda m: "withdraw" if m["signal"] is not None and m["signal"] < c else "stay"


async def naive(seat: str, port: Any, rng: Any) -> None:
    await _seat_loop(seat, port, _cutoff(0.30))


async def global_game(seat: str, port: Any, rng: Any) -> None:
    await _seat_loop(seat, port, _cutoff(0.78))


async def herder(seat: str, port: Any, rng: Any) -> None:
    base = _cutoff(0.78)
    await _seat_loop(seat, port, lambda m: "withdraw" if m["last_collapsed"] else base(m))


async def loyal(seat: str, port: Any, rng: Any) -> None:
    await _seat_loop(seat, port, lambda m: "stay")


async def runner(seat: str, port: Any, rng: Any) -> None:
    await _seat_loop(seat, port, lambda m: "withdraw")
