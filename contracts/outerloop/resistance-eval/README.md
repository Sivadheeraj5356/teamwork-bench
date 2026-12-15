# 29 — Resistance-Eval & Interrupt-Fixed Spyfall

- **Contract ID:** `outerloop/resistance-eval`
- **Status:** `SKELETON (unstarted)`
- **Category:** Conflict, Deception & Security
- **Origin / Year:** CMU / Fujitsu (2026)
- **Seats (Spec):** 4–5 agents
- **Website:** https://teamworkbench.ai/#outerloop-resistance-eval
- **Tag:** Held-Out Eval
- **Upstream License:** MIT
- **Upstream Repo:** https://github.com/Keyu-He/Social_Gym_Spartan

## Summary

Upgraded typed-MCP Resistance (cleanest 404 Elo signal, structurally isomorphic to sabotage detection) plus interrupt-fixed Spyfall—strictly firewalled from Tier 3 RL training.

## Setup & Loop

4–5 agents with hidden asymmetric factions. Fixes upstream _first_keyword regex flip in Resistance and turn-interrupt bug in Spyfall; deterministic held-out seeds.

## Target Metrics

Raw faction win rate decoupled from spy_double_fail_collision_rate, deductive_exclusion_acc, and secret_leak_rate.

## Failure Modes

Tacit spy miscoordination (double-fail collisions) · Logical elimination errors & gullibility · Accidental secret leakage

## Origin

Held-out split from CMU LTI's SocialGym (Keyu-He/Social_Gym_Spartan, MIT) and CMU / Fujitsu arXiv:2611.31821, grounded in Eskridge's The Resistance (2009) and Ushan's Spyfall (2014).

## Citations

- [He, K., et al. (2026). Social_Gym_Spartan. CMU LTI. GitHub: Keyu-He/Social_Gym_Spartan (MIT).](https://github.com/Keyu-He/Social_Gym_Spartan)
- [CMU / Fujitsu Research (2026). Multi-Agent Social Deduction Benchmarks. arXiv:2611.31821.](https://arxiv.org/abs/2611.31821)

## Implementing This Skeleton

1. Inspect the `loop` helper primitives: `loop kit`
2. Implement `contracts/outerloop/resistance-eval/contract.py` (using `loop.kit.TickKit` for native contracts, or `loop.adapter` when wrapping an upstream repository).
3. Replace the skipped placeholder tests in `contracts/outerloop/resistance-eval/test_contract.py` with unit, privacy (`redact`), accounting/invariant, pause/resume, and live `loop run` checks.
4. Update `status = "draft"` (or `"verified"` after review) in `contracts/outerloop/resistance-eval/contract.toml` and run `make test CONTRACT=outerloop/resistance-eval`.
