# 07 — Represent subwoofer arrays

Type: grilling
Status: closed
Blocked by: 01

Ruled out of scope 2026-12-18 during ticket 01 (domain model): the user deferred distributed systems and sub arrays; source types are narrowed to point sources and line arrays. See the map's Out of scope section.

## Question

Which subwoofer array topologies does the app support — cardioid, end-fire, gradient, plain clusters — and how is each modeled on top of the existing coherent LF summation in `coverage_sim.py`? What does the user configure per sub array?
