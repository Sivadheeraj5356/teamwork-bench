# 18 — Gift-Exchange Market (Incomplete Contracts)

- **Contract ID:** `classics/gift_exchange`
- **Status:** `DRAFT (single-model, unreviewed)`
- **Category:** Markets & Allocation
- **Origin / Year:** U. of Zurich (1993)
- **Seats (Spec):** 6–10 agents
- **Website:** https://teamworkbench.ai/#fehr-gift-exchange
- **Tag:** Incomplete Contracts

> **Implementation Status:** Unreviewed single-model draft (`4` seats: 2 firms + 2 workers, partner/stranger pairing). Needs colleague review.

## Summary

Employer agents post wages above market clearing without legally enforceable effort clauses, and worker agents freely choose costly hidden effort—testing reciprocity under incomplete contracts.

## Setup & Loop

Firms bid wages to hire workers; once hired, a worker chooses an uncontracted effort level (higher effort costs the worker linearly but multiplies firm revenue). Replaces memorized 1-shot Trust Games with a rich repeated market.

## Target Metrics

Wage–effort reciprocity slope, realized market surplus (% of efficient effort), shirking/exploitation rate, and reputation lift.

## Failure Modes

Opportunistic shirking after accepting generous wages · Low-wage / minimum-effort trap destroying surplus · Exploitation of trusting principals

## Origin

Ernst Fehr, Georg Kirchsteiger & Arno Riedl's landmark incomplete-contracts experiment (QJE, 1993), generalizing Berg et al.'s Trust Game (1995).

## Citations

- [Fehr, E., Kirchsteiger, G., & Riedl, A. (1993). Does Fairness Prevent Market Clearing? An Experimental Investigation. QJE, 108(2), 437–459.](https://doi.org/10.2307/2118338)
- [Berg, J., Dickhaut, J., & McCabe, K. (1995). Trust, Reciprocity, and Social History. GEB, 10(1), 122–142.](https://doi.org/10.1006/game.1995.1027)

## Quickstart

```bash
loop run contracts/classics/gift_exchange -s 6@policy:random --seed 42
loop inspect latest --lens public
loop view latest
```

Run this contract's tests:

```bash
make test CONTRACT=classics/gift_exchange
```
