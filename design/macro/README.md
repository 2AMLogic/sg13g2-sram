# macro

The 256 x 32 macro top (`macro.sch`) and the two array blocks under it. Pins, as in
`spec/sram.md`: `A[7:0] CEN CLK D[31:0] Q[31:0] GWEN WEN` plus one rail, `VDD`/`VSS`.

## Organization

Mux 2 (`design/column/README.md`): 128 rows x 64 physical columns, so the row decoder is
**7 bits, 128 wordlines**, not 8 bits and 256: `A[0]` is the column select, `A[7:1]` the
row. 256 wordlines would be a mux-1 array, the 256-cell bit line the column decision
rejected.

| Block | Role |
|---|---|
| `bl_pair` | the 128 `bitcell`s of one bit-line pair, one per `WL[r]` (vector instance `XB[127:0]`) |
| `bit_slice` | one I/O bit: 2 `bl_pair`, 2 `precharge` (shared `PRE_B`), `column_mux`, `sense_amp`, `write_driver` |
| `macro` | `addr_latch`, `control`, `row_decoder`, `data_latch`, 32 `bit_slice` (vector `XS[31:0]`), `out_latch` |

`bit_slice` reuses the column path blocks and the bitcell unchanged; it does not
instantiate `column/column.sch`, which hard-wires one selected row (`WL`) and 127 shared
unselected cells (`WLU`) for the bench.

## Protocol (first pass; timing closure is item 9)

- `addr_latch`/`data_latch`: transparent while `CLK` is low, hold while it is high, so the
  inputs are captured at the rising edge.
- `control`: `ACT = CLK & ~CEN`; `PRE_B = ACT` (precharge during the low phase and when
  disabled); `WLEN = ACT & delayed ACT` (wordline after precharge releases, falls with
  `CLK`); `SAE = WLEN & delayed WLEN & read`; `WE = WLEN & write`; write = `GWEN` and `WEN`
  both low. `SEL0/SEL0B/SEL1/SEL1B` decode the latched `A[0]`.
- `out_latch`: transparent while `SAE` is high, so `Q` holds the resolved value until the
  next read.
- `row_decoder`: `A[2:0]` -> `X[8]`, `A[6:3]` -> `Y[16]`, `WL[8j+k] = X[k] & Y[j] & WLEN`.

Sizing is a first pass.

## Verilog model

`macro.v` is a behavioural model of this macro, hand-written from the protocol above and
`macro.spice`. It has **no timing and is not timing evidence**. `macro_tb.v` is its
self-checking bench and `check_verilog_pins.py` compares its pins with `macro.spice` and the
LEF. `npm run test:verilog` runs all of it with its negative controls; it needs Icarus
Verilog and is a separate CI job, not part of `npm test`.

`WMASK_W` (default 1) is the width of `WEN`. 32 selects the per-bit decode proposed in PR
#130: `GWEN` low alone makes a write cycle, so `GWEN=0` with `WEN` all high writes nothing
and `Q` holds, where on `main` `GWEN=0, WEN=1` is a read that updates `Q`. Changing the
default is the one-line switch for the model; the pin check fails until the netlist and LEF
both match it.

### Behaviour left open

`spec/sram.md` fixes pins, widths and 1RW only. These are the model's choices, not spec
requirements. "Unknown" is X (Z inputs are treated as X).

| Case | Model |
|---|---|
| Read/write decode | As `control` in `macro.spice`: on `main`, `GWEN=0, WEN=1` reads and updates `Q` |
| Per-bit mask decode | Follows PR #130, which is not merged |
| `Q` before the first read; contents before the first write | Unknown |
| When `Q` changes | At the rising edge, with no delay |
| Read with an unknown address | `Q` unknown |
| Write with an unknown address | The written bits of **every** word become unknown; `Q` holds |
| Unknown `CEN` | Read: `Q` unknown. Write: written data unknown, `Q` holds |
| `GWEN`/`WEN` leave read or write undecided | Written data and `Q` both unknown. With `WMASK_W=1`, either one high is a read |
| Unknown mask bit in a write cycle (`WMASK_W=32`) | That bit of the word unknown |
| Unknown inputs on a disabled cycle | No effect |
| `CLK` going to X | Not an edge. A later X to 1 transition is one |
| Read of the address just written | Returns the new data (there is one port, so never same-cycle) |
| `VDD`/`VSS` | Plain `inout` ports; their values are ignored |
| Setup, hold, pulse width, input changes near the edge | Not modelled |
