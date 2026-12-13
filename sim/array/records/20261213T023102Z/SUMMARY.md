# Deterministic SRAM Write Signoff Evidence (20261213T023102Z)

Simulated. Input requests, benches and fleet reports are in the [source record](../20261213T011450Z/).

## 1. Extracted 6T Cell Substitution and Cell-End Waveforms

- Extracted subcircuit: `sg13g2_sram_bitcell_6t` (`layout/bitcell/sg13g2_sram_bitcell_6t.gds`, LVS `match`, pdk-bound SPICE SHA-256 `fa1063ab85549df9…`).
- Access-device bit-line trace: `BL` → `RBL_t0` (1.9828 Ω) → `BL__t0` (`X$1`, Q side); `BLB` → `RBLB_t0` (1.9828 Ω) → `BLB__t0` (`X$4`, QB side).
- Boundary: cell-local parasitics of selected `XC0` inside schematic `design/column/column.spice`. Column wire RC, wordline RC, and full macro PEX remain out of scope pending #107, #108, and #30.

| Corner | Polarity | Crossing (ns) | Flip delay (ns) | Sample after cross (ns) | L_drv pin (mV) | L_drv access (mV) | Comp droop pin (mV) | Pass |
|---|---|---:|---:|---:|---:|---:|---:|---|
| `mos_tt/1.200V/27C` | write0 | 1.09803 | 0.088 | 0.85197 | 0.1923 | 0.1923 | 82.05 | True |
| `mos_tt/1.200V/27C` | write1 | 1.077 | 0.067 | 0.873 | 0.1789 | 0.1788 | 63.28 | True |
| `mos_fs/1.080V/-40C` | write0 | 1.13083 | 0.1208 | 0.81917 | 0.1071 | 0.1071 | 109.83 | True |
| `mos_fs/1.080V/-40C` | write1 | 1.10023 | 0.0902 | 0.84977 | 0.1158 | 0.1158 | 85.63 | True |

## 2. Paired Stiff vs Loaded-Complement Trip Sweeps (> 0.5 V Criterion)

Each bracket runs from the highest passing sampled level (inclusive) to the next failing level (exclusive).

| Corner | Polarity | Grid | Stiff bracket (V) | Loaded bracket (V) | Stiff margin_lo (V) | Loaded margin_lo (V) | Delta margin_lo (mV) |
|---|---|---|---|---|---:|---:|---:|
| `mos_tt/1.200V/27C` | write0 | 25 mV | `[0.4, 0.425)` | `[0.4, 0.425)` | 0.399808 | 0.399808 | +0.0 |
| `mos_tt/1.200V/27C` | write1 | 25 mV | `[0.4, 0.425)` | `[0.4, 0.425)` | 0.399821 | 0.399821 | +0.0 |
| `mos_tt/1.200V/27C` | write0 | 2 mV diag | `[0.416, 0.418)` | `[0.416, 0.418)` | 0.415808 | 0.415808 | +0.0 |
| `mos_tt/1.200V/27C` | write1 | 2 mV diag | `[0.416, 0.418)` | `[0.416, 0.418)` | 0.415821 | 0.415821 | +0.0 |
| `mos_fs/1.080V/-40C` | write0 | 25 mV | `[0.35, 0.375)` | `[0.35, 0.375)` | 0.349893 | 0.349893 | +0.0 |
| `mos_fs/1.080V/-40C` | write1 | 25 mV | `[0.35, 0.375)` | `[0.35, 0.375)` | 0.349884 | 0.349884 | +0.0 |
| `mos_fs/1.080V/-40C` | write0 | 2 mV diag | `[0.372, 0.374)` | `[0.37, 0.372)` | 0.371893 | 0.369893 | -2.0 |
| `mos_fs/1.080V/-40C` | write1 | 2 mV diag | `[0.372, 0.374)` | `[0.37, 0.372)` | 0.371884 | 0.369884 | -2.0 |

### Separation of FS (1.08 V, −40 °C) Grading Shift vs Complement Loading

- **Effect 1 (grading criterion > 0 V → > 0.5 V)**: Applying signed |Q-QB| > 0.5 V instead of > 0 V on the schematic stiff sweep moves the highest passing FS sample from 0.375 V to 0.35 V (archived) and 0.375 V to 0.35 V (fresh ngspice-47). On the 2 mV extracted stiff sweep, the highest passing sampled level changes by -0.002 V (write-0) / -0.002 V (write-1).
- **Effect 2 (loaded complement vs stiff VDD)**: Replacing stiff VDD with the loaded cell-pin complement waveform on the same extracted cell under the > 0.5 V criterion changes the highest passing sampled level by 0.0 V (write-0) and 0.0 V (write-1) on the 25 mV grid, and by -0.002 V (write-0) / -0.002 V (write-1) on the 2 mV diagnostic grid.

## 3. Deterministic Write Grid & Weak-Driver Control

- 45/45 requested corners passed (45 returned rows, report status `pass`, all_pass=True).
- Worst overall margin: `[0.249796, 'mos_sf/1.080V/-40C']`; worst write-0: `[0.249796, 'mos_sf/1.080V/-40C']`; worst write-1: `[0.24981, 'mos_sf/1.080V/-40C']`.
- 0.5 V differential bar audit across measured corners: 1 corner(s) shifted (worst under 0.5 V bar: `[0.249796, 'mos_sf/1.080V/-40C']`).
- Weak-driver negative control (`0.15 um` stacks, `mos_tt/1.200V/25C`): detected (both polarities have negative margin and fail to write). Report status `error`, corner status `error`, margin=`-0.064208` V (write-0 L_drv=`0.464208` V, write-1 L_drv=`0.463697` V).
- Write grid model sources match the v0.3.0 pin: True. All 3 shards match the staged model hashes: True. OSDI preload hashes match: True. Worker image revision comparison: `not_comparable` (`worker_stamp_unavailable`).
- Write grid ngspice client SHA-256 `39ca1adb826660324c3626f72bd946ec40704f0f3fc8e243c623f76e24b3eee2`, worker SHA-256 `e12148baf532d879d2e2053cecc5b498680bd4156a0dc3f69ce4f83e741e1314`. Banners match: True. Binary digests match: False.
- Weak-driver control model sources match the v0.3.0 pin: True. All 1 shards match the staged model hashes: True. OSDI preload hashes match: True. Worker image revision comparison: `not_comparable` (`worker_stamp_unavailable`).
- Weak-driver control ngspice client SHA-256 `39ca1adb826660324c3626f72bd946ec40704f0f3fc8e243c623f76e24b3eee2`, worker SHA-256 `e12148baf532d879d2e2053cecc5b498680bd4156a0dc3f69ce4f83e741e1314`. Banners match: True. Binary digests match: False.

## 4. Shared-`PRE_B` Access Bench Half-Select Retention & Unselected BL Min

- 45/45 requested corners passed (45 returned rows, report status `pass`, all_pass=True).
- Half-selected retention (preloaded bit 0): `hs_retained_all_corners=True`; worst `Q-QB` while WL high: write-1 `(-0.879939, 'mos_ff/1.080V/125C')`, write-0 `(-0.879947, 'mos_ff/1.080V/125C')`.
- Minimum unselected BL/BLB while WL high: write-1 `(-0.00328122, 'mos_fs/1.320V/-40C')` .. `(0.02367, 'mos_ss/1.080V/125C')`; write-0 `(-0.00328311, 'mos_fs/1.320V/-40C')` .. `(0.0213818, 'mos_ss/1.080V/125C')`.
- Comparison with #43 (`71.1553 mV` vs `0.6 V` bar on 1.0 ns WL column bench): 45/45 measured corners fall below 0.6 V. At nominal, the write-1 pulse lasted 3.0772 ns and the unselected line reached -2.47 mV.

## 5. Assessment of the Provisional 25 mV Band & Macro-Port Coverage

- **Provisional 25 mV deterministic guard band**: The deterministic write grid passed 45/45 requested corners (all_pass=True). The minimum reported margin is 249.80 mV (worst at mos_sf/1.080V/-40C). The weak-driver result is detected (measured margin -0.064208 V). Across TT and FS, the maximum absolute difference between highest passing sampled levels is 0.0 mV on the 25 mV grid and 2.0 mV on the 2 mV grid. At FS the fine brackets bound the continuous loaded-minus-stiff threshold difference to (-4, 0) mV. The driver-low sample follows the cell crossing by 0.819-0.873 ns. The 25 mV guard band remains provisional. The archived schematic FS grading change spans one 25 mV step. The extracted cell covers XC0 in a schematic column. Macro routing and LVS are tracked in #107, #108 and #30. The access grid passed 45/45 requested corners (all_pass=True). At 45 measured corners the unselected bit line discharged below 0.6 V. Statistical mismatch across PVT is tracked in #359.
- **Macro-port coverage boundary**: No macro-port coverage is claimed by this record. sim/array/bench_access.cir exercises one real data slice (XS[0]) plus dummy loads for slices 1..31; any macro-port coverage claim requires complementary 32-bit writes through design/macro/macro.spice and readback of both the addressed word and preloaded neighbors after each write at every claimed corner.
