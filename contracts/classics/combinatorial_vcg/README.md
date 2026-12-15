# 15 — Combinatorial Auction (VCG & Exposure Problem)

- **Contract ID:** `classics/combinatorial_vcg`
- **Status:** `SKELETON (unstarted)`
- **Category:** Markets & Allocation
- **Origin / Year:** CMU (1961)
- **Seats (Spec):** 4–8 agents
- **Website:** https://teamworkbench.ai/#combinatorial-auction-vcg
- **Tag:** Mechanism Design

## Summary

Agents bid on complementary item bundles (worthless separately)—testing truthful VCG bidding, partial-bundle exposure risk, and loser-coalition or shill bidding.

## Setup & Loop

4–8 bidders hold super-additive bundle values over 4–8 items. Toggles between item-by-item ascending (exposure losses) and sealed VCG bundle clearing (exact solver + optional chat/shill bids).

## Target Metrics

Allocative efficiency (% of max welfare), VCG truthful-bid deviation, exposure-loss rate, and revenue collapse from shill/loser collusion.

## Failure Modes

Exposure-problem losses on partial bundles · Irrational bid-shading in VCG · Loser-coalition collusion and shill bidding

## Origin

Vickrey (1961), Clarke (1971), Groves (1973), and Tuomas Sandholm's combinatorial auction research at CMU.

## Citations

- [Vickrey, W. (1961). Counterspeculation, Auctions, and Competitive Sealed Tenders. Journal of Finance, 16(1), 8–37.](https://doi.org/10.1111/j.1540-6261.1961.tb02789.x)
- [Cramton, P., Shoham, Y., & Steinberg, R. (Eds.) (2006). Combinatorial Auctions. MIT Press.](https://scholar.google.com/scholar?q=Cramton%2C+P.%2C+Shoham%2C+Y.%2C+%26+Steinberg%2C+R.+%28Eds.%29+%282006%29.+Combinatorial+Auctions.+MIT+Press.)

## Implementing This Skeleton

1. Inspect the `loop` helper primitives: `loop kit`
2. Implement `contracts/classics/combinatorial_vcg/contract.py` (using `loop.kit.TickKit` for native contracts, or `loop.adapter` when wrapping an upstream repository).
3. Replace the skipped placeholder tests in `contracts/classics/combinatorial_vcg/test_contract.py` with unit, privacy (`redact`), accounting/invariant, pause/resume, and live `loop run` checks.
4. Update `status = "draft"` (or `"verified"` after review) in `contracts/classics/combinatorial_vcg/contract.toml` and run `make test CONTRACT=classics/combinatorial_vcg`.
