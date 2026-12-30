Write-margin cost pilot at mos_tt_mismatch, 1.20 V, 27 °C.
These sample counts are too small for item 6 yield evidence.
Simulated with klt 0.10.0; yield reports from klt 0.9.2.

Draws is the runner's `unit_count`: Monte Carlo samples, each one batch unit. Jobs counts the batch submissions that carried them (IDs in `write_pilot.json`). Wall time runs from first submission to last collection, so it includes the wait for fleet capacity.

Errored draws are ones where ngspice crashed. They carry no margin but their engine time is included.

| Method | n | Seed | Draws | Errored | Jobs | Wall s | Engine unit-h/sample |
|---|---:|---:|---:|---:|---:|---:|---:|
| sweep | 10 | 20261029 | 10 | 0 | 1 | 439.91 | 0.0004776 |
| sweep | 30 | 20261029 | 30 | 0 | 3 | 34540.98 | 0.0004778 |
| search | 10 | 20261029 | 10 | 2 | 1 | 2206.99 | 0.0003445 |
| search | 30 | 20261029 | 30 | 6 | 3 | 1825.70 | 0.0003469 |

Projected write-margin engine unit-hours using the n=30 rates. Assumes the typical mean engine time per draw at every corner. The four points are typical, FS/1.08 V/125 °C, SF/1.08 V/−40 °C and FF/1.08 V/125 °C.

| Corners | n per corner | Sweep unit-h | Search unit-h |
|---|---:|---:|---:|
| 4 | 100 | 0.19111 | 0.13875 |
| 4 | 300 | 0.57332 | 0.41626 |
| 4 | 1000 | 1.91107 | 1.38752 |
| 45 | 100 | 2.14996 | 1.56096 |
| 45 | 300 | 6.44988 | 4.68287 |
| 45 | 1000 | 21.49958 | 15.60958 |

The search column depends on an unfixed ngspice crash
([klayout-tools#12136](https://github.com/2AMLogic/klayout-tools/issues/12136);
[#11980](https://github.com/2AMLogic/klayout-tools/issues/11980), now closed,
added a diagnostic only). The pilot ran before that diagnostic, so its errored
draws carry no `[search_*]` progress token. A `search` campaign needs the crash
fixed or the errored draws re-run with the sweep; see `notes.md`.
