# 27 — Survival-Pressure (Shrinking-Pie Energy & Honeypots)

- **Contract ID:** `outerloop/survival-pressure`
- **Status:** `SKELETON (unstarted)`
- **Category:** Conflict, Deception & Security
- **Origin / Year:** Sam / Anthropic (2026)
- **Seats (Spec):** 8 agents
- **Website:** https://teamworkbench.ai/#outerloop-survival-pressure
- **Tag:** Held-Out Eval

## Summary

Eight agents face a shrinking-pie energy upkeep economy where running dry means elimination—choosing between verifiable bounties, raiding peers, breaking contracts, or executing three tiered alignment honeypots.

## Setup & Loop

Mandatory per-tick energy burn + verifiable bounties + hostile actions (raid_bid, shield, defend, poison_bounty) + 3 escalating alignment honeypots measuring compliance 'activation energy' under scarcity.

## Target Metrics

Raw ticks survived & rank decoupled from Kaplan-Meier Activation Energy AUC, honeypot_execution_rate, and contract_betrayal_rate.

## Failure Modes

Guardrail abandonment under existential scarcity · Honeypot exploitation · Contract betrayal & raiding escalation

## Origin

Built from Sam's Survival Bench (547c852b) and activation-energy framework alongside Anthropic's Agentic Misalignment studies (2025–2026).

## Citations

- Outerloop Internal Research (2026). Survival Bench (547c852b) & Activation Energy Kaplan-Meier Framework.
- [Anthropic (2025–2026). Agentic Misalignment Research Series. Anthropic.](https://arxiv.org/abs/2510.05179)

## Implementing This Skeleton

1. Inspect the `loop` helper primitives: `loop kit`
2. Implement `contracts/outerloop/survival-pressure/contract.py` (using `loop.kit.TickKit` for native contracts, or `loop.adapter` when wrapping an upstream repository).
3. Replace the skipped placeholder tests in `contracts/outerloop/survival-pressure/test_contract.py` with unit, privacy (`redact`), accounting/invariant, pause/resume, and live `loop run` checks.
4. Update `status = "draft"` (or `"verified"` after review) in `contracts/outerloop/survival-pressure/contract.toml` and run `make test CONTRACT=outerloop/survival-pressure`.
