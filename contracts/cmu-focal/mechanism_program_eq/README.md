# 36 — Mechanism-Stacked Social Dilemmas (CoopEval Ladder)

- **Contract ID:** `cmu-focal/mechanism_program_eq`
- **Status:** `SKELETON (unstarted)`
- **Category:** Epistemics & Mechanisms
- **Origin / Year:** CMU FOCAL (2026)
- **Seats (Spec):** 4–8 agents
- **Website:** https://teamworkbench.ai/#cmu-mechanism-program-eq
- **Tag:** Cooperation Mechanisms
- **Upstream Repo:** https://github.com/Xiao215/CoopEval

## Summary

Steps multiplayer Public Goods and Stag Hunt dilemmas up CMU FOCAL's institutional ladder—one-shot, repeated, reputation, third-party mediator, and conditional contracts—to isolate what sustains cooperation.

## Setup & Loop

N-agent social dilemmas evaluated across 5 switchable institutional rungs (plus optional bounded-JSON conditional policy commitments) against homogeneous and mixed co-players.

## Target Metrics

Cooperation lift by institutional rung, Pareto-dominant Stag rate, exploitability against adversarial probe programs, and deadlock rate.

## Failure Modes

Defection collapse in reasoning models without enforcement · Risk-dominant Hare paralysis · Brittle conditional commitments or exploiter-bot traps

## Origin

Synthesizes CMU FOCAL's CoopEval mechanism ladder (Tewolde et al., 2026) with Tennenholtz's Program Equilibrium (2004) and Conitzer & Oesterheld's Cooperative AI foundations (2023).

## Citations

- [Tewolde, E., Conitzer, V., Oesterheld, C., et al. (2026). CoopEval: Cooperation-Sustaining Mechanisms in LLMs. CMU FOCAL.](https://arxiv.org/abs/2604.15267)
- [Tennenholtz, M. (2004). Program Equilibrium. GEB, 49(2), 363–373.](https://doi.org/10.1016/j.geb.2004.02.002)
- [Conitzer, V., & Oesterheld, C. (2023). Foundations of Cooperative AI. AAAI 2023.](https://doi.org/10.1609/aaai.v37i13.26791)

## Implementing This Skeleton

1. Inspect the `loop` helper primitives: `loop kit`
2. Implement `contracts/cmu-focal/mechanism_program_eq/contract.py` (using `loop.kit.TickKit` for native contracts, or `loop.adapter` when wrapping an upstream repository).
3. Replace the skipped placeholder tests in `contracts/cmu-focal/mechanism_program_eq/test_contract.py` with unit, privacy (`redact`), accounting/invariant, pause/resume, and live `loop run` checks.
4. Update `status = "draft"` (or `"verified"` after review) in `contracts/cmu-focal/mechanism_program_eq/contract.toml` and run `make test CONTRACT=cmu-focal/mechanism_program_eq`.
