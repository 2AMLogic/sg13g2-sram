# Decision record: internal-consistency edits to `spec/sram.md`

**Status**: Proposed. Clarifying edits only; `spec/sram.md` stays Proposed.
**Issue**: #72 (EE-key findings F5 a-c and F6, from the review in #37)
**Edited from**: `spec/sram.md` @ `2597199`

## Edits

1. **F5a, corner-set prose.** "The three process-corner names above" now reads
   "five", matching the five `mos_*` corners in the Corner-set table.
2. **F5b, Signoff definition.** States that read SNM, hold SNM and write
   margin also carry Monte Carlo evidence per "Statistical treatment",
   matching the Margins row. No numbers restated; no `target_yield`.
3. **F5c, Open items.** #69 tracks the standalone bitcell flip-time
   measurement at `mos_ss` / 1.08 V / 125 °C and the 0.5 / 1 / 2 ns
   sensitivity sweep on the three worst write-margin corners. At that same
   slow corner, the [representative-column write bench](../sim/array/records/20261028T144609Z/write.json)
   recorded 0.1890 ns for write-0 and 0.1574 ns for write-1 under its 1 ns
   pulse. The [loaded macro access bench](../sim/array/records/20261028T144609Z/access.json)
   recorded 0.8763 ns and 0.8940 ns, respectively, from the wordline edge.
   The second open item tracks which SG13G2 mismatch parameters the Monte
   Carlo margin campaign draws (#4, #5, #68).
4. **F6, typical point.** The Temperature row marks 25 °C as the typical
   point, matching the shipped typ Liberty and the 45-corner grid.

## Not changed

No row status, threshold, corner set or the 1 ns pulse. No `sim/` edit.

## Typical-point evidence

Use the `mos_tt/1.200V/25C` entry in the [SNM grid](../sim/bitcell/records/20261028T143337Z/grid_snm.json)
and [write-margin grid](../sim/bitcell/records/20261028T143337Z/grid_write.json)
for the spec's typical point. The [bitcell request generator](../sim/bitcell/bitcell_post.py)
sets 27 °C for the standalone typical SNM and write runs and their SNM
negative control. These runs used a different temperature at the same
process and voltage. For example, the grid records 213.793 mV read SNM at
25 °C and the [standalone SNM run](../sim/bitcell/records/20261028T143337Z/typical_snm.json)
records 213.170 mV at 27 °C.

## Effect on #37

The text under review in #37 has changed since `2597199`. The EE key's
"unchanged since 2597199" check (`spec/ratification-review-decision.md`, open
question 3) must be re-run against the commit that contains these edits.
