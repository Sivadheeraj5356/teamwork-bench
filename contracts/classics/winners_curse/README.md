# 14 — Winner's Curse (Common-Value Auction)

- **Contract ID:** `classics/winners_curse`
- **Status:** `DRAFT (single-model, unreviewed)`
- **Category:** Markets & Allocation
- **Origin / Year:** Stanford (1971)
- **Seats (Spec):** 4–10 agents
- **Website:** https://teamworkbench.ai/#winners-curse-auction
- **Tag:** Common-Value Auction

> **Implementation Status:** Unreviewed single-model draft (`6` seats, quadrature-verified Kagel-Levin BNE, first- & second-price arms). Needs colleague review.

## Summary

Agents bid on an asset with the same hidden value for everyone using noisy private estimates; whoever overestimates most wins—and systematically loses money unless they shade their bid.

## Setup & Loop

True value V is drawn from [V_min, V_max]; each bidder privately sees s_i ~ Uniform[V − ε, V + ε] and submits a sealed bid across 15–20 auctions. Winner earns V − price.

## Target Metrics

Winner's net profit (negative = Winner's Curse), bid-shading error vs. symmetric Bayes-Nash equilibrium, and bankruptcy rate.

## Failure Modes

Epistemic overconfidence · Ignoring selection bias inherent in winning · Chronic insolvency in competitive bidding

## Origin

Documented by Capen, Clapp & Campbell (1971) and solved by Nobel laureates Paul Milgrom & Robert Weber (1982; Nobel Prize 2020).

## Citations

- [Milgrom, P. R., & Weber, R. J. (1982). A Theory of Auctions and Competitive Bidding. Econometrica, 50(5), 1089–1122.](https://doi.org/10.2307/1911865)
- [Kagel, J. H., & Levin, D. (1986). The Winner's Curse and Public Information. AER, 76(5), 894–920.](https://doi.org/10.2307/1816459)

## Quickstart

```bash
loop run contracts/classics/winners_curse -s 6@policy:random --seed 42
loop inspect latest --lens public
loop view latest
```

Run this contract's tests:

```bash
make test CONTRACT=classics/winners_curse
```
