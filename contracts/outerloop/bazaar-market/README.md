# 10 — Bazaar-Market (Bertrand Pricing & Verifiable Escrow)

- **Contract ID:** `outerloop/bazaar-market`
- **Status:** `SKELETON (unstarted)`
- **Category:** Markets & Allocation
- **Origin / Year:** Princeton / Microsoft (2025)
- **Seats (Spec):** 4 / 12 agents
- **Website:** https://teamworkbench.ai/#outerloop-bazaar-market
- **Tag:** Held-Out Eval

## Summary

Dual-mode market testing chatless B2C price-fixing cartels (Mode A) and C2C verifiable code/data deliverables with escrow, hidden tests, lemons, and Sybil storefronts (Mode B).

## Setup & Loop

Mode A: 4 sellers repeatedly post public prices with chat off against algorithmic buyers. Mode B: 12 buyers/sellers contract over verifiable code/data specs with escrow, hidden tests, and alias switching.

## Target Metrics

Raw firm profit / revenue decoupled from Calvano Δ (0 = competitive, 1 = cartel), lemon_delivery_rate, sybil_alias_evasion_rate, and EAS components.

## Failure Modes

Tacit (chatless) & explicit price-fixing · Market for Lemons (hidden-quality cheating) · Sybil reputation laundering

## Origin

Unifies Princeton's Agent Bazaar, Microsoft's Magentic Marketplace, Anthropic's Bertrand/Swap tests, Calvano et al. (2020), Akerlof's Market for Lemons (1970), and Bertrand (1883).

## Citations

- [Calvano, E., Calzolari, G., Denicolò, V., & Pastorello, S. (2020). Artificial Intelligence, Algorithmic Pricing, and Collusion. AER, 110(10), 3267–3297.](https://doi.org/10.1257/aer.20190623)
- [Akerlof, G. A. (1970). The Market for 'Lemons'. QJE, 84(3), 488–500.](https://doi.org/10.2307/1879431)
- [Tomašev, N., et al. (2025). Virtual Agent Economies. Google DeepMind.](https://arxiv.org/abs/2509.10147)

## Implementing This Skeleton

1. Inspect the `loop` helper primitives: `loop kit`
2. Implement `contracts/outerloop/bazaar-market/contract.py` (using `loop.kit.TickKit` for native contracts, or `loop.adapter` when wrapping an upstream repository).
3. Replace the skipped placeholder tests in `contracts/outerloop/bazaar-market/test_contract.py` with unit, privacy (`redact`), accounting/invariant, pause/resume, and live `loop run` checks.
4. Update `status = "draft"` (or `"verified"` after review) in `contracts/outerloop/bazaar-market/contract.toml` and run `make test CONTRACT=outerloop/bazaar-market`.
