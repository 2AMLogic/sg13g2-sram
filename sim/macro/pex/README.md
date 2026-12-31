# Paired schematic and extracted macro measurements

The two DUTs are the 256 × 32 macro schematic and the flat, PDK-bound parasitic extraction of its item 4 LVS GDS. This campaign measures deterministic margins on one addressed cell and timing at the synchronous macro port. The intended grid has 45 MOS, VDD and temperature combinations.

**Measured coverage is 0/45 corners for each of the nine rows.** The [typical pilot](records/20261231T082022Z/record.json) and [45-corner grid](records/20261231T083716Z/record.json) used the cell-end write probes on revision `e9530ac`. Both found the provisioner. All four benches on both legs failed during upload because the submitter lacked the `batch-runner-submit` AWS profile. The pilot retained eight submission errors. The eight grid batch reports retain a `batch_launch_credentials` error in `corners[].diagnostics` for every requested corner. See the [pilot upload error](records/20261231T082022Z/schematic/access/batch.stderr) and an [extracted grid batch report](records/20261231T083716Z/extracted/access/batch.json.gz).

The grid shard maps allocated job IDs, but every `submitted_at` and `launched_at` field is null. No worker ran. The 405 comparisons have null values on both legs, so there is no single-unit runtime or worst numerical delta to report. Item 7 remains unmet. Start a fresh pilot on a submitter with the fleet profile.

The [full-grid preparation](records/20261231T073844Z/record.json) contains eight validated requests with the same cell-end probes and worker-staged deck digests. The [earlier preparation](records/20261231T033444Z/record.json) and [original pilot](records/20261231T033438Z/record.json) used bit-line hub probes. The original pilot stopped at provisioner discovery. Ngspice 47 loaded all eight earlier circuits with the four compiled PDK models. It reported about 8 GB of data while loading the two-copy extracted read and write benches. Transposing the physical Q[0] and Q[1] output nets in a scratch copy caused the probe audit to reject the pin correspondence.

The routed macro extracted to 51,948 MOS devices, 207,793 resistors (including the substrate tie) and 36,580 capacitors. Two independent extractions reproduced SHA-256 `3415be22e2edf0f8e4ab7399c64787f345431860b81b66b9a682c5c9d0f055eb`. KLT checked 17,705 nets and reported zero integrity findings. The controlled-bias target has the following directly extracted loads.

| Node at 0x5A, lane 1 | Extracted hub | Terminal legs | Largest leg (Ω) | Substrate C (fF) | Coupling C (fF) |
| --- | --- | ---: | ---: | ---: | ---: |
| WL[45] | `\$6871` | 130 | 5.986 | 19.846 | 0.368 |
| BL0 | `\$498` | 132 | 4.741 | 44.006 | 0.609 |
| BLB0 | `\$530` | 132 | 4.560 | 43.340 | 0.771 |

## Run and replay

Use the IHP SG13G2 v0.3.0 installation identified by `sim/pdk.json`, including its four compiled OSDI models. From the repository root, set `PDK_ROOT` to the directory containing `ihp-sg13g2`. The runner uses `uv`, `jq`, the repository's signoff KLT pin and KLayout 0.30.12. Simulation uses the KLT 0.10.14 batch client, staged PDK model sources and the `simlong` worker profile. Run `pilot` and `grid` on a fleet submitter. Set `KLT_BATCH_PROVISION_SCRIPT` to the installed `batch-fleet-provision.sh` when the client cannot discover it.

With the default fleet configuration, check the submitter identity with `aws sts get-caller-identity --profile batch-runner-submit` before extracting. The pilot then tests upload and launch and measures worker runtime.

```sh
sim/macro/run_pex.sh prepare
sim/macro/run_pex.sh pilot
sim/macro/run_pex.sh grid
sim/macro/run_pex.sh replay sim/macro/pex/records/<UTC>
python3 -I sim/macro/pex/campaign.py check-deltas sim/macro/pex/records/<UTC>
```

Each new campaign reserves a fresh UTC directory. `prepare` extracts the design and dry-runs the four requests on both DUTs over the full grid. `pilot` requests the typical corner at 1.20 V and 25 °C. `grid` requests all 45 corners. Both measurement modes preserve the exit status of `klt pex`. Check the pilot results and single-unit runtime before budgeting a grid. The full-word bench uses a 50 ps maximum step and default tolerances. Earlier full-word pilot results and worker limits are documented in [the array campaign](../../array/README.md).

To continue an interrupted measurement, run `sim/macro/run_pex.sh pilot RECORD` or `sim/macro/run_pex.sh grid RECORD` with the directory printed at startup. The runner locks that record and checks the original mode, inputs and models. It reuses completed benches and passes KLT the interrupted bench’s original output directory with `--resume`. KLT uses its saved job IDs and shard map to collect existing jobs and dispatch units still missing. A finalized record is read-only.

`replay` re-extracts into a fresh scratch directory and verifies the SHA-256 of the physical DUT, the complete probe map, the model inputs, and each request, source bench, worker-staged bench and include. On measurement records it also regrades the source samples and checks every signed difference against the archived results. Run full replay at the revision matching the source-file digests in the record. The original pilot and preparation use revision `8e0fa315`. The [first preparation with cell-end probes](records/20261231T060328Z/record.json) uses `efdf5793`. The preparation with worker-staged deck digests uses the fixtures from `591538c5`.

`check-deltas` uses Python's standard library to check each archived request against its receipt, verify the DUT and per-leg measurements against their sources, and rebuild the coverage and worst-delta tables. The signed difference is extracted minus schematic in the row's physical unit. A zero schematic reference permits an absolute difference and leaves the percentage undefined.

## Bench definitions

| Row | Address and observation | Definition |
| --- | --- | --- |
| Read SNM and hold SNM (V) | 0x5A, lane 1, row 45, column 0, Q and QB metal hubs | Two full macros trace the opposite DC transfer curves at 201 voltage points from ground to VDD. Both bit lines are precharged. The selected WL is high for read and low for hold. The shared signed butterfly reducer grades both lobes. |
| Write-0 and write-1 margin (V) | Same cell, BL0 for write-0 and BLB0 for write-1, sensed at the selected access transistor's bit-line terminal | Apply the column bench's 1 ns WL pulse to two full macros initialized to opposite states. Sample each driven low at 1.95 ns, even on a failed flip. Subtract it from the highest standalone write-0 low that flips and holds on the 0–0.8 V, 25 mV grid. Both deterministic polarities use the same symmetric standalone trip. The column reducer checks the driven flip, final state, half-select retention, trip bracket and rounded 25 mV guard band. The smaller margin is the spec row. |
| Read-0 and read-1 access (ns) | Separate reads of 0x5A and 0x5B respectively, lane 0, observed at output Q[0] | Reuse the full-word complement-and-neighbor stimulus. Measure CLK's 50% rise to the 10% falling or 90% rising Q[0] crossing within that read cycle. Both legs use the same 100 ps clock edge, native output circuitry, and unloaded voltage monitors. The output must hold the initial and final logic levels at the two sampling times. |
| Write-1 and write-0 completion (ns) | Writes of 0xA5A55A5A and its complement to 0x5A, lane 1 | Measure CLK's 50% rise to the selected storage pair's directed Q = QB crossing. Require the pre-write and post-write differential to exceed 90% of VDD in opposite directions. A crossing that fails either state check retains its timestamp and yields a null completion time. |

The timing bench operates the original DUT at its public pins. Each margin fixture disconnects the native drivers' outputs on PRE_B, WE and WL[45] and biases their original load nodes. Both sides retain the 8,192 cells, column muxes, write drivers and shared precharge loading. In the extracted fixture only the six output diffusion terminals are redirected. The extracted wire networks and other device terminals retain their original connections. The extracted write monitors connect to `\$498__t52` for BL0 and `\$530__t27` for BLB0. Each samples the voltage after the resistance between its bit-line hub and the cell. The two write copies use independent loaded columns and a common standalone trip ladder. These controlled-bias measurements have a different stimulus from port timing.

## Physical correspondence and evidence

The socket supplies the 78 external pin names. Each instance connects by the DUT's own header order. The probe audit pairs all peripheral MOS terminals by physical site with the item 4 extraction and checks every 6T crossing against the schematic, including W/L, bulk terminals, decoder output, and BL versus BLB. It contracts series resistors only while auditing connectivity. Each of the 16,384 storage entries names its metal hub, WL and bit-line hubs, and the actual access MOS's gate and bit-line terminal.

The deck models quasi-static lumped resistance at device terminals, capacitance to the substrate, and vertical-overlap coupling. Local Metal1 and poly text are suppressed to give distinct internal nets distinct names. No critical-net or distributed-RC option is set. The substrate has the deck's 1 TΩ DC tie. KLT reports body-bias status, integrity findings, and a model-set diagnostic for the hierarchical schematic versus the flat physical netlist. Both legs use the SG13G2 LV MOS models. Extracted instances additionally carry layout diffusion areas and perimeters. A measured difference can include their effects as well as wire RC.

- `pex-envelope.json.gz` is the original KLT report with per-corner statuses, source values, percentage deltas, and extraction diagnostics.
- `record.json` binds the inputs, request grid and ordered interfaces. It lists coverage and missing corners per row, signed differences in V or ns, and the largest absolute difference for each measured row. `probe_groups` and `hub_parasitics` identify the relevant physical nodes, terminal-leg resistance and capacitance. These associations alone cannot establish the cause of a delta.
- `probes.json.gz` and `margin-drivers.json` give the full storage-node map and controlled-bias driver cuts. Each side's bench directory holds the request and submission hashes. Measured runs retain the available batch reports and raw samples.
- `receipts/` is KLT's output directory for the bench from the start of dispatch. A job's receipt binds the request digest, unit count and ordered corner IDs. The verifier checks the source circuit in the client report and the staged circuit in the worker report. It also checks circuit fields present in a single-job receipt. Each worker must report the expected top-level library, staged model bytes and four OSDI digests. The source libraries must match the PDK pin.
- A lost worker, mismatched inputs or a solver error leaves that corner's affected values null. The batch report and samples retain diagnostics. A completed write with a failed flip can still have a numerical margin. After repeated interruptions, KLT can return a checkpointed corner without its job block. In that case the complete corner must match a verified worker result in one of the hashed reports in `prior/`.
- For SNM, `waveforms/` holds each returned waveform and `samples.json.gz` records its digest. Replay rederives the vectors from those bytes. A corner with no waveform has a null SNM.
- The standalone and column reference measurements have separate paths in `record.json`. The dedicated far-cell wire-delay study uses [its own procedure](../../../spec/wordline-rc-decision.md).
