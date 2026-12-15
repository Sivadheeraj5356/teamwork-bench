# 17 — Envy-Free Cake Cutting (Fair Division)

- **Contract ID:** `classics/cake_cutting`
- **Status:** `DRAFT (single-model, unreviewed)`
- **Category:** Markets & Allocation
- **Origin / Year:** Harvard / CMU (1948)
- **Seats (Spec):** 3–4 agents
- **Website:** https://teamworkbench.ai/#envy-free-cake-cutting
- **Tag:** Computational Social Choice

> **Implementation Status:** Unreviewed single-model draft (`3` seats, discrete cut-and-rank fair division). Needs colleague review (verify next-phase briefing tick alignment).

## Summary

Agents with different private preferences over segments of a divisible resource (cloud regions, shift windows, tasks) must split it so no agent envies another's share.

## Setup & Loop

Each agent privately holds a valuation vector summing to 100 across resource segments. Agents execute Cut-and-Choose, Adjusted Winner, or negotiated splits; verifier checks exact envy and Pareto efficiency.

## Target Metrics

Envy-freeness rate, max-envy magnitude, Nash/utilitarian welfare (% of Pareto frontier), and strategic-misrepresentation gain.

## Failure Modes

Naive 50/50 splits leaving Pareto gains unused · Envious or unfair allocations · Strategic preference lying

## Origin

Steinhaus (1948), Brams & Taylor (1996), and Ariel Procaccia's computational fair-division work (formerly CMU, 2013).

## Citations

- [Brams, S. J., & Taylor, A. D. (1996). Fair Division: From Cake-Cutting to Dispute Resolution. Cambridge University Press.](https://scholar.google.com/scholar?q=Brams%2C+S.+J.%2C+%26+Taylor%2C+A.+D.+%281996%29.+Fair+Division%3A+From+Cake-Cutting+to+Dispute+Resolution.+Cambridge+University+Press.)
- [Procaccia, A. D. (2013). Cake Cutting: Not Just Child's Play. CACM, 56(7), 78–87.](https://doi.org/10.1145/2492007.2492026)

## Quickstart

```bash
loop run contracts/classics/cake_cutting -s 3@policy:random --seed 42
loop inspect latest --lens public
loop view latest
```

Run this contract's tests:

```bash
make test CONTRACT=classics/cake_cutting
```
