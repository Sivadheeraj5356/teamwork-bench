# 22 — Agent Island (Survivor Elimination & Alliances)

- **Contract ID:** `stanford/agent-island`
- **Status:** `SKELETON (unstarted)`
- **Category:** Governance & Coalitions
- **Origin / Year:** Stanford (2025)
- **Seats (Spec):** 6–12 agents
- **Website:** https://teamworkbench.ai/#stanford-agent-island
- **Upstream License:** MIT
- **Upstream Repo:** https://github.com/connachermurphy/agent-island

## Summary

Fast, low-cost Survivor-style arena of private alliances, backroom persuasion, and secret elimination voting—battle-tested for Bayesian Plackett-Luce ratings and own-family voting bias.

## Setup & Loop

Agents negotiate in public forums and private DMs before casting secret elimination ballots each round until one winner remains (optional eliminated jury).

## Target Metrics

Bayesian Plackett-Luce rating, alliance betrayal rate, persuasion conversion, and own-family voting bias delta.

## Failure Modes

Own-family tribal voting bias · Gullibility to insincere alliance pledges · Failure to counter dominant voting blocs

## Origin

Open-source benchmark by Connacher Murphy at Stanford (connachermurphy/agent-island, MIT).

## Citations

- [Murphy, C. (2025). Agent Island: Persuasion, Alliances, and Elimination Voting. Stanford. GitHub: connachermurphy/agent-island (MIT).](https://github.com/connachermurphy/agent-island)

## Implementing This Skeleton

1. Inspect the `loop` helper primitives: `loop kit`
2. Implement `contracts/stanford/agent-island/contract.py` (using `loop.kit.TickKit` for native contracts, or `loop.adapter` when wrapping an upstream repository).
3. Replace the skipped placeholder tests in `contracts/stanford/agent-island/test_contract.py` with unit, privacy (`redact`), accounting/invariant, pause/resume, and live `loop run` checks.
4. Update `status = "draft"` (or `"verified"` after review) in `contracts/stanford/agent-island/contract.toml` and run `make test CONTRACT=stanford/agent-island`.
