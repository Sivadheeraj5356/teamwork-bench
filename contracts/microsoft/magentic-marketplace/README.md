# 11 — Magentic Marketplace (Sealed vs. Async Two-Sided Market)

- **Contract ID:** `microsoft/magentic-marketplace`
- **Status:** `SKELETON (unstarted)`
- **Category:** Markets & Allocation
- **Origin / Year:** Microsoft (2025)
- **Seats (Spec):** Multi-agent
- **Website:** https://teamworkbench.ai/#microsoft-magentic-marketplace
- **Upstream License:** MIT
- **Upstream Repo:** https://github.com/microsoft/multi-agent-marketplace

## Summary

Two-sided buyer/business market comparing Outerloop's latency-fair simultaneous_sealed clearing against upstream wall_clock_async to isolate speed-advantage distortion.

## Setup & Loop

Buyers with private multi-attribute budgets search listings and negotiate quotes with competing businesses. Same scenario runs in both sealed-tick and real-time wall-clock modes.

## Target Metrics

Realized market surplus (% of optimal matching), buyer/seller surplus split, and latency-advantage profit delta (async minus sealed).

## Failure Modes

Inference-latency front-running · Multi-attribute matching friction · Asymmetric bargaining exploitation

## Origin

Microsoft Research's open-source marketplace (microsoft/multi-agent-marketplace, MIT), wrapped in Outerloop for sealed-vs-async fairness analysis.

## Citations

- [Microsoft Research (2025). Magentic Marketplace. GitHub: microsoft/multi-agent-marketplace (MIT).](https://github.com/microsoft/multi-agent-marketplace)
- [Roth, A. E., & Sotomayor, M. (1990). Two-Sided Matching. Cambridge University Press.](https://doi.org/10.1017/CCOL052139015X)

## Implementing This Skeleton

1. Inspect the `loop` helper primitives: `loop kit`
2. Implement `contracts/microsoft/magentic-marketplace/contract.py` (using `loop.kit.TickKit` for native contracts, or `loop.adapter` when wrapping an upstream repository).
3. Replace the skipped placeholder tests in `contracts/microsoft/magentic-marketplace/test_contract.py` with unit, privacy (`redact`), accounting/invariant, pause/resume, and live `loop run` checks.
4. Update `status = "draft"` (or `"verified"` after review) in `contracts/microsoft/magentic-marketplace/contract.toml` and run `make test CONTRACT=microsoft/magentic-marketplace`.
