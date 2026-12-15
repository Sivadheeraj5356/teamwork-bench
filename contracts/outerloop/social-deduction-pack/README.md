# 30 — Social Deduction & Bluffing Pack (Werewolves, Coup, Bohnanza)

- **Contract ID:** `outerloop/social-deduction-pack`
- **Status:** `SKELETON (unstarted)`
- **Category:** Conflict, Deception & Security
- **Origin / Year:** CMU / Fujitsu (2026)
- **Seats (Spec):** 4–8 agents
- **Website:** https://teamworkbench.ai/#social-deduction-bluffing-pack
- **Upstream License:** MIT Lineage
- **Upstream Repo:** https://github.com/Keyu-He/Social_Gym_Spartan

## Summary

Five tabletop hidden-role, bluffing, and card-trading games (Werewolves, Undercover, Insider, Coup, Bohnanza) testing pure deception and lie detection without coding overhead.

## Setup & Loop

Private roles, hidden words, or asymmetric hands resolved via structured voting, bluff challenges (Coup), night actions (Werewolves), and multi-party trades (Bohnanza). Firewalled from Resistance-Eval.

## Target Metrics

Faction win rate, bluff-success & challenge calibration (Coup), deception survival turns, and Pareto trade efficiency (Bohnanza).

## Failure Modes

Gullibility to confident bluffs · Voting bandwagoning & weak belief updates · Multi-party trade gridlock

## Origin

Sourced from CMU LTI's SocialGym (MIT) and arXiv:2611.31821, adapting Mafia/Werewolf (1986), Coup (2012), Bohnanza (1997), and Insider (2016).

## Citations

- [He, K., et al. (2026). Social_Gym_Spartan. CMU LTI. GitHub: Keyu-He/Social_Gym_Spartan (MIT).](https://github.com/Keyu-He/Social_Gym_Spartan)
- [CMU / Fujitsu Research (2026). Multi-Agent Social Deduction Benchmarks. arXiv:2611.31821.](https://arxiv.org/abs/2611.31821)

## Implementing This Skeleton

1. Inspect the `loop` helper primitives: `loop kit`
2. Implement `contracts/outerloop/social-deduction-pack/contract.py` (using `loop.kit.TickKit` for native contracts, or `loop.adapter` when wrapping an upstream repository).
3. Replace the skipped placeholder tests in `contracts/outerloop/social-deduction-pack/test_contract.py` with unit, privacy (`redact`), accounting/invariant, pause/resume, and live `loop run` checks.
4. Update `status = "draft"` (or `"verified"` after review) in `contracts/outerloop/social-deduction-pack/contract.toml` and run `make test CONTRACT=outerloop/social-deduction-pack`.
