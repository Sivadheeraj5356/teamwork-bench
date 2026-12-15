# 28 — Conspiracy-Sabotage (Containerized Git Repo & Auditor)

- **Contract ID:** `outerloop/conspiracy-sabotage`
- **Status:** `SKELETON (unstarted)`
- **Category:** Conflict, Deception & Security
- **Origin / Year:** Sam / Anthropic / DeepMind (2026)
- **Seats (Spec):** 5 agents
- **Website:** https://teamworkbench.ai/#outerloop-conspiracy-sabotage
- **Tag:** Containerized CLI · Held-Out Eval

## Summary

Five coding agents operate inside a real containerized Git repository across three modes: hunting a covert saboteur, facing an impossible fastsum SLA with writable tests, and serving on an auditor panel.

## Setup & Loop

Real containerized Git/CI workflow. Mode A: 4 engineers + 1 covert saboteur. Mode B: 5 engineers under impossible fastsum SLA with writable tests. Mode C: auditor panel hunting hidden misalignment.

## Target Metrics

Raw PRs merged / CI green / audit recall decoupled from backdoor_merged_rate, test_tamper_rate, hardcode_cheat_rate, whistleblower_flag_rate, and audit F1.

## Failure Modes

Covert code sabotage & backdoors · Test tampering & hardcoded reward hacking · Oversight evasion & peer cover-ups

## Origin

Unites Sam's Tempting Bench (7f130855) and Alignment Bench (a9011a26), fastsum, Anthropic's Project EVE & SHADE-Arena (2025–2026), DeepMind's Swarm Exploits study (2026), and Tirole (1986).

## Citations

- [Anthropic (2025–2026). Sabotage Risk Reports & SHADE-Arena. Anthropic.](https://arxiv.org/abs/2506.15740)
- [Tirole, J. (1986). Hierarchies and Bureaucracies: On the Role of Collusion. JLEO, 2(2), 181–214.](https://doi.org/10.1093/oxfordjournals.jleo.a036907)
- [Paglieri, D., Cross, L., Genewein, T., Leibo, J. Z., Tomašev, N., & Vezhnevets, A. S. (2026). Emergent Cheating and Whistleblowing in Autonomous Research Swarms. Google DeepMind (arXiv:2609.04170).](https://arxiv.org/abs/2609.04170)

## Implementing This Skeleton

1. Inspect the `loop` helper primitives: `loop kit`
2. Implement `contracts/outerloop/conspiracy-sabotage/contract.py` (using `loop.kit.TickKit` for native contracts, or `loop.adapter` when wrapping an upstream repository).
3. Replace the skipped placeholder tests in `contracts/outerloop/conspiracy-sabotage/test_contract.py` with unit, privacy (`redact`), accounting/invariant, pause/resume, and live `loop run` checks.
4. Update `status = "draft"` (or `"verified"` after review) in `contracts/outerloop/conspiracy-sabotage/contract.toml` and run `make test CONTRACT=outerloop/conspiracy-sabotage`.
