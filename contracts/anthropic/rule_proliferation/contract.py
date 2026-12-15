"""Skeleton contract for 20 — Rule Proliferation (Warehouse Rulebook) (`anthropic/rule_proliferation`).

Status: SKELETON (unstarted). See `README.md` for the full TeamworkBench specification,
target metrics, failure modes, and citations.
Website: https://teamworkbench.ai/#anthropic-rule-proliferation
Upstream repo to wrap or align with: https://github.com/anthropics/multi-agent-political-economy
"""
from __future__ import annotations

from typing import Any

from loop.core import Outcome, SeatSpec
from loop.kit import Action, TickKit, TickState


class Move(Action):
    """TODO: Replace with the contract's real action schema(s)."""

    pass_turn: bool = True


class State(TickState):
    """TODO: Define JSON-serializable trial state for pause/resume snapshots."""


class RuleProliferationContract(TickKit[State]):
    """TODO: Implement `anthropic/rule_proliferation`."""

    name = "anthropic/rule_proliferation"
    state_model = State
    actions = (Move,)

    def seats(self, params: dict[str, Any]) -> list[SeatSpec]:
        n = int(params.get("n_seats", 5))
        return [SeatSpec(f"seat_{i}", "agent") for i in range(n)]

    def setup(self, params: dict[str, Any], rng: Any) -> State:
        raise NotImplementedError(
            "Skeleton contract `anthropic/rule_proliferation` is not implemented yet — see README.md."
        )

    def opening(self, state: State, emit: Any) -> None:
        raise NotImplementedError("TODO: Emit initial public and private observations.")

    def step(self, state: State, actions: dict[str, Any], rng: Any, emit: Any) -> Outcome | None:
        raise NotImplementedError("TODO: Advance one tick and return Outcome when finished.")
