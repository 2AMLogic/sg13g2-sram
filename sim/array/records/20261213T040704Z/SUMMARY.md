# December schematic write grid and weak-driver control replay

Reprocessed the archived measurements from the December fleet campaign using
[`array_post.py`](../../array_post.py) at commit
`64ea14a9e0f6e3bdf0f3828db2544d01220576b0` (SHA-256
`e062558acce2a3b5bf8d0e565ee9d925e90dfcdf5ca5f53f0879b4b3dee676c2`).
The replay used the recorded 1.95 ns driven-low samples and applied the
resolved-trip check and 25 mV guard band in integer microvolts.

| Report | Raw simulator report | Earlier reduction | Replay result |
|---|---|---|---|
| 45-corner grid | [write_grid.json.gz](../20261213T011450Z/reports/write_grid.json.gz) | [write_grid.json](../20261213T023102Z/write_grid.json) | [45 of 45 pass with resolved trips](write_grid.json). Minimum margin 0.249796 V at a 0.250 V trip, `mos_sf/1.080V/-40C`. |
| 0.15 µm weak-driver control | [negctl_write.json.gz](../20261213T011450Z/reports/negctl_write.json.gz) | [negctl_write.json](../20261213T023102Z/negctl_write.json) | [Both polarities fail, with a resolved trip](negctl_write.json). Minimum margin −0.064208 V at a 0.400 V trip, `mos_tt/1.200V/25C`. |

The original corner and polarity verdicts and margins reproduced. Both
replay reports include the trip resolution flags and fixed-sample definition.
The [fleet summary](../20261213T023102Z/SUMMARY.md) records the model and
engine hashes, the unavailable worker image PDK stamp and the weak control's
unreached crossings.

Run these commands from the repository root to reproduce the JSON files.

```sh
reports=sim/array/records/20261213T011450Z/reports
out=$(mktemp -d)
python3 -I sim/array/array_post.py write "$reports/write_grid.json.gz" grid > "$out/write_grid.json"
python3 -I sim/array/array_post.py write "$reports/negctl_write.json.gz" negctl_weak_driver > "$out/negctl_write.json"
```
