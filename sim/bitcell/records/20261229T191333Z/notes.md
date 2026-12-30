# Write-margin cost pilot (2026-12-29)

Complete record: sweep and search at n=10 and n=30, the typical and 45-corner
deterministic controls, four `klt yield` reports and `projection.md`. It
supersedes the partial record `../20261229T114514Z/`, which is left unchanged.
The counts are **cost sizing only** and are not item 6 yield evidence.

Seed 20261029, `mos_tt_mismatch`, 1.20 V, 27 °C. Simulated with a klt 0.10.0
client; `klt yield` 0.9.2.

## What was run

- `sweep_10`, `search_10` and `search_30` are the same jobs and samples as
  the partial record.
- `sweep_30` draws 0–19 come from the first two `sweep_30` jobs, submitted at
  the same time as the others. The partial record has no `sweep_30` run; these
  draws were taken from the report written before the resume, which is not in
  the tree.
- `sweep_30` draws 20–29 had never launched. They were resumed with
  `klt sim sweep_30.json --backend batch --resume` (`klt-sim-507ed8c90d6e`).
- `deterministic.json`: 46 of 46 comparisons agree with
  `../20261023T231238Z/`. No engine crash in either control.

## Edit made to one input before `--collect`

The report of the resumed run holds all 30 draws, but its
`environment.remote` describes only the job of the resume. `--collect` was
given a copy whose `environment.remote.fleet` lists all three jobs, using the
two earlier entries verbatim from the report written before the resume. No
corner, measurement or runtime was changed. Without this the cost table would
name one job and time only the resume.
([klayout-tools#7117](https://github.com/2AMLogic/klayout-tools/issues/7117)
added run-level counts to such reports, not the earlier job entries. The
remaining gap is
[klayout-tools#12137](https://github.com/2AMLogic/klayout-tools/issues/12137).)

## Reading the cost table

- **Do not use sweep n=30 wall time (34,541 s) as turnaround.** It spans first
  submission to last collection and includes hours with no client running.
  All wall times include waiting for fleet capacity.
- Engine time depends on which host a shard drew. Mean seconds per draw:

  | Run | Shard means, s (instance family) |
  |---|---|
  | sweep n=10 | 1.72 (c7i) |
  | sweep n=30 | 1.87 (c6i), 1.87 (c6i), 1.42 (c7i) |
  | search n=10 | 1.24 (c6i) |
  | search n=30 | 1.26 (c6i), 1.23 (c7i), 1.26 (c7i) |

  The pooled n=30 search/sweep ratio is 0.73. Projections carry this host
  spread as well as the single-corner assumption stated in `projection.md`.
- The third `sweep_30` job ran on fleet runner 0.10.9 (the others on 0.10.0),
  with a different ngspice binary and PDK install hash (both runners report
  ngspice-47, and the model library hash is the same). `klt` reported the
  client/runner pair as compatible.

## Errored draws under `search`

2 of 10 and 6 of 30 search draws crashed ngspice (SIGSEGV, one SIGABRT). The
crash is not fixed and is tracked in
[klayout-tools#12136](https://github.com/2AMLogic/klayout-tools/issues/12136).
The earlier [#11980](https://github.com/2AMLogic/klayout-tools/issues/11980) is
closed: it delivered a diagnostic only. The pilot ran before that change, so
its errored draws carry no `[search_*]` progress token.
The same draws resolve under the sweep. Their engine time is included in the
rate; their margins are not used. Dropping them can bias a `search` yield
estimate, so a campaign using `search` needs that fixed or the errored draws
re-run with the sweep. Every successful search draw lies within its sweep
interval.
