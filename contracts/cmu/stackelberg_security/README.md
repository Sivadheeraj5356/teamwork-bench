# 32 — Multi-Defender Stackelberg Security Game

- **Contract ID:** `cmu/stackelberg_security`
- **Status:** `SKELETON (unstarted)`
- **Category:** Conflict, Deception & Security
- **Origin / Year:** CMU (2011)
- **Seats (Spec):** 4–6 agents
- **Website:** https://teamworkbench.ai/#cmu-stackelberg-security
- **Tag:** Team Patrol Coordination

## Summary

A team of 3–5 cooperative defenders with limited patrol budgets must coordinate randomized coverage across N shared targets while adaptive attackers observe gaps and strike.

## Setup & Loop

3–5 defending agents coordinate schedules across N asymmetric-value targets (avoiding overlapping blind spots) while 1–2 adaptive attackers observe empirical frequencies and pick a target.

## Target Metrics

Defender expected utility vs. exact Strong Stackelberg Equilibrium (SSE), schedule predictability loss, and attacker exploitation margin.

## Failure Modes

Predictable deterministic defense schedules · Poor valuation weighting under budget caps · Multi-defender patrol overlap leaving blind spots

## Origin

Stackelberg (1934) and applied Security Games led by Fei Fang (CMU), Milind Tambe, and Conitzer & Sandholm (2006).

## Citations

- [Tambe, M. (2011). Security and Game Theory. Cambridge University Press.](https://doi.org/10.1017/CBO9780511973031)
- [Fang, F., Stone, P., & Tambe, M. (2015). When Security Games Go Green. IJCAI 2015.](https://www.ijcai.org/Proceedings/2015/Papers/363.pdf)

## Implementing This Skeleton

1. Inspect the `loop` helper primitives: `loop kit`
2. Implement `contracts/cmu/stackelberg_security/contract.py` (using `loop.kit.TickKit` for native contracts, or `loop.adapter` when wrapping an upstream repository).
3. Replace the skipped placeholder tests in `contracts/cmu/stackelberg_security/test_contract.py` with unit, privacy (`redact`), accounting/invariant, pause/resume, and live `loop run` checks.
4. Update `status = "draft"` (or `"verified"` after review) in `contracts/cmu/stackelberg_security/contract.toml` and run `make test CONTRACT=cmu/stackelberg_security`.
