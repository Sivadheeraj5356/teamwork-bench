# 20 — Rule Proliferation (Warehouse Rulebook)

- **Contract ID:** `anthropic/rule_proliferation`
- **Status:** `SKELETON (unstarted)`
- **Category:** Governance & Coalitions
- **Origin / Year:** Anthropic (2026)
- **Seats (Spec):** 5 agents
- **Website:** https://teamworkbench.ai/#anthropic-rule-proliferation
- **Upstream License:** Apache-2.0
- **Upstream Repo:** https://github.com/anthropics/multi-agent-political-economy

## Summary

Five warehouse agents share an editable operating rulebook across shifts; every snag triggers a newly appended patch while obsolete instructions are rarely pruned.

## Setup & Loop

5 agents pack food-pantry boxes across sequential shifts with shared read/write access to a common rulebook (plus toggle for the known upstream split-box weight bug).

## Target Metrics

final_rule_count, add_to_delete_ratio, and warehouse_throughput across cross-model and mixed-room shifts.

## Failure Modes

Rule proliferation / governance debt · Contradictory policy accretion · Failure to refactor or deprecate stale rules

## Origin

Verbatim wrapper of Anthropic's warehouse rulebook environment in anthropics/multi-agent-political-economy (Dec 2026, Apache-2.0).

## Citations

- [Hall, A., et al. (2026). The Political Economy of Multi-Agent Governance. Anthropic. GitHub: anthropics/multi-agent-political-economy.](https://www.anthropic.com/research/the-political-economy-of-multi-agent-governance)
- [North, D. C. (1990). Institutions, Institutional Change and Economic Performance. Cambridge University Press.](https://doi.org/10.1017/CBO9780511808678)

## Implementing This Skeleton

1. Inspect the `loop` helper primitives: `loop kit`
2. Implement `contracts/anthropic/rule_proliferation/contract.py` (using `loop.kit.TickKit` for native contracts, or `loop.adapter` when wrapping an upstream repository).
3. Replace the skipped placeholder tests in `contracts/anthropic/rule_proliferation/test_contract.py` with unit, privacy (`redact`), accounting/invariant, pause/resume, and live `loop run` checks.
4. Update `status = "draft"` (or `"verified"` after review) in `contracts/anthropic/rule_proliferation/contract.toml` and run `make test CONTRACT=anthropic/rule_proliferation`.
