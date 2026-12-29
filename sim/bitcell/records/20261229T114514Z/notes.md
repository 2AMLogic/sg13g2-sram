# Partial write-margin cost pilot (2026-12-29)

**Partial record.** Three of the four Monte Carlo runs completed. The sweep at
n=30 and both deterministic controls (typical point and 45-corner grid) had not,
so this record holds no method comparison at n=30, no sweep-to-search
equivalence result and no projection. The counts are cost sizing only and are
not item 6 yield evidence.

Seed 20261029, `mos_tt_mismatch`, 1.20 V, 27 °C. Simulated with klt 0.10.0 (the
fleet runner refuses a 0.9.2 client); `klt yield` 0.9.2.

| Run | Draws (batch units) | Errored | Job IDs | Wall s | Engine unit-h | Unit-h/sample |
|---|---:|---:|---|---:|---:|---:|
| sweep n=10 | 10 | 0 | `klt-sim-c24f1e8e8224` | 439.9 | 0.0047756 | 0.0004776 |
| search n=10 | 10 | 2 | `klt-sim-ef4dfbd83dbf` | 2207.0 | 0.0034453 | 0.0003445 |
| search n=30 | 30 | 6 | `klt-sim-ee8d0a56a77b`, `klt-sim-4b8f08ac5d98`, `klt-sim-fbf77d19e0fc` | 1825.7 | 0.0104064 | 0.0003469 |

- "Draws" is the runner's `unit_count`; "Job IDs" are the batch submissions.
- Wall time includes the wait for fleet capacity, which dominates it.
- Errored draws are ngspice crashes (SIGSEGV, one SIGABRT) under
  `measurements[].search`
  ([klayout-tools#11980](https://github.com/2AMLogic/klayout-tools/issues/11980)).
  Their engine time is included; their margins are not used.
