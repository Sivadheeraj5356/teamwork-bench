# 16 — Kidney Exchange (Multi-Way Barter Cycle)

- **Contract ID:** `cmu/kidney_exchange`
- **Status:** `DRAFT (single-model, unreviewed)`
- **Category:** Markets & Allocation
- **Origin / Year:** CMU / Stanford (2004)
- **Seats (Spec):** 6–15 agents
- **Website:** https://teamworkbench.ai/#cmu-kidney-exchange
- **Tag:** Market Design

> **Implementation Status:** Unreviewed single-model draft (`4` hospital seats, exact 2/3-way cycle clearing + Ashlagi-Roth withholding). Needs colleague review.

## Summary

Each agent holds a resource it cannot use and needs one held by another, with no direct 2-way swap—requiring 3- or 4-way trade cycles while resisting strategic endowment hiding.

## Setup & Loop

Directed compatibility graph requiring 3- or 4-cycles. Agents either discover cycles via negotiation or report endowments to a clearinghouse (hiding easy internal pairs boosts local count but shrinks global matches).

## Target Metrics

Global match efficiency (% of maximum cycle cover), truthful-disclosure rate, and welfare loss from strategic hiding.

## Origin

Alvin Roth, Tayfun Sönmez & Utku Ünver (2004, Nobel Prize 2012) and Tuomas Sandholm's kidney-exchange algorithms at CMU (2007).

## Citations

- [Roth, A. E., Sönmez, T., & Ünver, M. U. (2004). Kidney Exchange. QJE, 119(2), 457–488.](https://doi.org/10.1162/0033553041382157)
- [Abraham, D. J., Blum, A., & Sandholm, T. (2007). Clearing Algorithms for Barter Exchange Markets. ACM EC 2007.](https://doi.org/10.1145/1250910.1250954)

## Quickstart

```bash
loop run contracts/cmu/kidney_exchange -s 4@policy:random --seed 42
loop inspect latest --lens public
loop view latest
```

Run this contract's tests:

```bash
make test CONTRACT=cmu/kidney_exchange
```
