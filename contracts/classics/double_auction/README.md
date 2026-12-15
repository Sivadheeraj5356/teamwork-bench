# 12 — Continuous Double Auction (Order-Book Price Discovery)

- **Contract ID:** `classics/double_auction`
- **Status:** `DRAFT (single-model, unreviewed)`
- **Category:** Markets & Allocation
- **Origin / Year:** Purdue / Chapman (1962)
- **Seats (Spec):** 10–20 agents
- **Website:** https://teamworkbench.ai/#continuous-double-auction
- **Tag:** Order-Book Market

> **Implementation Status:** Unreviewed single-model draft (`6` seats: 3 buyers + 3 sellers, induced-value CDA + Gode-Sunder ZI policy). Needs colleague review.

## Summary

Buyers with private reservation values and sellers with private unit costs trade directly on a live limit order book—testing competitive price discovery vs. order-book volatility and sniping.

## Setup & Loop

Agents submit limit bids/asks or market orders across discrete trading periods; trades match deterministically on price-time priority against exact theoretical Walrasian equilibrium price and volume.

## Target Metrics

Allocative efficiency (% of theoretical max gains from trade), RMS price deviation from competitive equilibrium, and bid-ask spread / volatility.

## Failure Modes

Failure to discover equilibrium prices · Liquidity dry-ups and order-book sniping · Leaving profitable trades unexecuted

## Origin

Nobel laureate Vernon Smith's foundational experimental-economics market (1962; Nobel Prize 2002)—the gold-standard deterministic test of decentralized price discovery.

## Citations

- [Smith, V. L. (1962). An Experimental Study of Competitive Market Behavior. Journal of Political Economy, 70(2), 111–137.](https://doi.org/10.1086/258609)
- [Gode, D. K., & Sunder, S. (1993). Allocative Efficiency of Markets with Zero-Intelligence Traders. JPE, 101(1), 119–137.](https://doi.org/10.1086/261868)

## Quickstart

```bash
loop run contracts/classics/double_auction -s 6@policy:random --seed 42
loop inspect latest --lens public
loop view latest
```

Run this contract's tests:

```bash
make test CONTRACT=classics/double_auction
```
