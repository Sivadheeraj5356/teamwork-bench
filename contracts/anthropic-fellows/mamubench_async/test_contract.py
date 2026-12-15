"""Acceptance test skeleton for `anthropic-fellows/mamubench_async`.

Remove the skip marker once `contract.py` is implemented and verify:
- Config validation & deterministic replay under identical seeds
- Strict privacy (`loop.core.redact` public + per-seat lenses never leak hidden state)
- Economic / accounting / game-theoretic invariants
- Mid-trial snapshot pause/resume (`--stop-at` / `--from`)
- Live `loop run`, `loop view`, and `loop export atif`
- Terminology hygiene (use contract / seat / trial / lens)
"""
from __future__ import annotations

import pytest


@pytest.mark.skip(reason="Skeleton contract `anthropic-fellows/mamubench_async` — implement contract.py first.")
def test_contract_implemented() -> None:
    """Replace with full unit, invariant, privacy, and live `loop run` tests."""
    raise AssertionError("Not implemented")
