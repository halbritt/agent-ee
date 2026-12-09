# Router acceleration and pure-Rust bridge benchmark — 2026-12-09

Apples-to-apples before/after comparison of `kicad-route-engine route-native`
across the 6 preregistered matched boards (`krt-matched-2026-11-09`), the debug
board `sonde_u`, and the 2 stated-fab-rules boards (`esp_prog_fabrules`,
`tigard_fabrules`). Both sides ran serially (one board at a time) on `proximal`
using the exact same prepared `route-in/` inputs (`bench.py reuse`) and the same
`kicad-cli pcb drc --refill-zones` scorer against each board's own rules.

## Versions and environment

| Item | Before | After |
| --- | --- | --- |
| `kicad-route` commit | `a36247663b2809168a5bd5a939d12cb340e6c72d` (`main`) | `a3b9e29f191abf2026a1ad1885fb211cc5face15` (`wt/m3-bridge`) |
| `kicad-route-engine` SHA-256 | `c3e940812b09ec007aee8e21b292db236f1b4c4415f30cade27c80ddb3c2f2e2` | `03f0a810772329c7c36baaa58d4b216ad5383355c3af6076b518a57c8ee19545` |
| `agent-ee` commit | `a2bfab4a8cdcdc8a778deb70067440b14c96cbc6` (`main`) | `772cc443` (`wt/m5-benchmarks` on M4 `8bf3bfbc`) |
| Flags (`board_route_argv`) | single-threaded default, Python bridge | `--threads auto` (resolved to `8`), `--bridge-mode auto` |
| Host / toolchain | `proximal` (i5-11400F, 6C/12T), `rustc 1.99.1`, `kicad-cli` / `pcbnew` `10.0.8`, Python `3.14.4` | same |
| Raw runs (`KRT_BENCH_RUNS`) | `~/.local/share/agent-ee/router-accel-before-20261209/` | `~/.local/share/agent-ee/router-accel-after-20261209/` |

Host load note: BEFORE ran serially at host `load1` ~6.6 (`psi_cpu` 2.15); AFTER
ran serially at `load1` 19.99 -> 16.56 (`psi_cpu` 9.43 -> 14.47) due to
concurrent host activity, so multi-threaded `rust_route` wall times in AFTER
reflect CPU contention while `native_export` and `native_apply_validate` reflect
bridge and parallel `kicad-cli` gains.

## Result in brief

- **No regression on passing boards (2 of 6 chosen, 1 of 2 stated-fab-rules, plus `sonde_u`)**:
  `complex_hierarchy`, `flat_hierarchy`, `tigard_fabrules`, and `sonde_u` all
  pass with `0` open connections and `0` introduced DRC errors under each
  board's own rules.
- **`flat_hierarchy` track length improved**: `1543.70 mm -> 1526.04 mm` (`-17.66 mm`,
  same `10` vias, `via_bias_half` winning arm) and total route wall time fell
  `14.1s -> 11.6s` (`native_apply_validate` `9477 ms -> 5283 ms`). Earlier M3
  testing (`ebfc18c`) exposed a KiCad 10 `(attr (teardrop (type padvia)))`
  refill-zone classification bug in `export.rs` on `flat_hierarchy`; commit
  `a3b9e29f` resolved it.
- **Pure-Rust bridge elimination of `pcbnew` startup**: On boards without
  copper/mask stroke text (`tigard_fabrules`, `tigard`, `esp_prog`,
  `esp_prog_fabrules`), `native_export` dropped from `645–845 ms` to `8–27 ms`
  (`31–80x` faster), and `tigard_fabrules` `native_apply_validate` dropped from
  `2597 ms` to `859 ms` (`3.0x` faster; `0` Python/`pcbnew` calls during apply),
  cutting `tigard_fabrules` route wall time from `5.5s` to `2.8–3.9s`.
- **Boards still failing search limits**: `esp_prog` / `esp_prog_fabrules` remain
  `unroutable` (exit `3`, pad U2-2 enclosed by foreign copper polygon), and
  `tigard`, `esp32_devkit_lipo`, and `stickhub` still hit `budget_exhausted`
  (`100,000` expansions, exit `4`) on all 8 portfolio arms.
- **Determinism at `--threads 8`**: 3 repeated runs each on `flat_hierarchy`,
  `complex_hierarchy`, `tigard_fabrules`, and `sonde_u` produced bit-identical
  `.kicad_pcb` SHA-256 outputs (`1` unique hash per board).

## Before / after outcomes and board metrics

All metrics are from `direct_route.py` (`route-kicad-route-direct`) scored by
`bench.py score()` (`kicad-cli pcb drc --refill-zones` against each board's
own normalized `.kicad_pro`/`.kicad_dru`).

| Board | Side | Status (exit) | Opens | DRC errors (new) | Vias | Track mm | Route wall (s) | DRC wall (s) |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `complex_hierarchy` | Before | `complete` (0) | 0 | 0 (0) | 0 | 1057.49 | 4.7 | 1.296 |
| `complex_hierarchy` | After | `complete` (0) | 0 | 0 (0) | 0 | 1057.49 | 4.8 | 1.624 |
| `flat_hierarchy` | Before | `complete` (0) | 0 | 2 (0) | 10 | 1543.70 | 14.2 | 2.346 |
| `flat_hierarchy` | After | `complete` (0) | 0 | 2 (0) | 10 | 1526.04 | 11.7 | 2.195 |
| `tigard` | Before | `work_exhausted` (5) | — | — | — | — | 2.8 | — |
| `tigard` | After | `budget_exhausted` (4) | — | — | — | — | 2.8 | — |
| `esp32_devkit_lipo` | Before | `budget_exhausted` (4) | — | — | — | — | 2.4 | — |
| `esp32_devkit_lipo` | After | `budget_exhausted` (4) | — | — | — | — | 4.4 | — |
| `stickhub` | Before | `budget_exhausted` (4) | — | — | — | — | 3.0 | — |
| `stickhub` | After | `budget_exhausted` (4) | — | — | — | — | 3.7 | — |
| `esp_prog` | Before | `unroutable` (3) | — | — | — | — | 0.8 | — |
| `esp_prog` | After | `unroutable` (3) | — | — | — | — | 0.1 | — |
| `sonde_u` | Before | `complete` (0) | 0 | 36 (0) | 2 | 512.10 | 3.4 | 0.991 |
| `sonde_u` | After | `complete` (0) | 0 | 36 (0) | 3 | 526.08 | 5.0 | 1.057 |
| `esp_prog_fabrules` | Before | `unroutable` (3) | — | — | — | — | 1.0 | — |
| `esp_prog_fabrules` | After | `unroutable` (3) | — | — | — | — | 0.2 | — |
| `tigard_fabrules` | Before | `complete` (0) | 0 | 6 (0) | 109 | 1884.41 | 5.5 | 0.873 |
| `tigard_fabrules` | After | `complete` (0) | 0 | 6 (0) | 109 | 1884.41 | 3.9 | 1.014 |

## Phase timing breakdown and bridge / portfolio telemetry

| Board | Side | `native_export` (ms) | `rust_route` (ms) | `native_apply_validate` (ms) | `rust_refill_repair` (ms) | `final_publish` (ms) | `export` / `apply` backend (fallback) | Threads / winning arm | Expanded / work |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | --- | --- |
| `complex_hierarchy` | Before | 1025 | 238 | 3310 | — | 30 | python / python | 1 / — | 8,993 / 4,968,928 |
| `complex_hierarchy` | After | 1316 | 629 | 2611 | — | 30 | python (`copper_or_mask_text`) / rust | 8 / `escape_first` | 8,993 / 4,901,625 |
| `flat_hierarchy` | Before | 1322 | 1371 | 9477 | 1827 | 37 | python / python | 1 / — | 46,900 / 38,716,682 |
| `flat_hierarchy` | After | 1253 | 2288 | 5283 | 2620 | 47 | python (`copper_or_mask_text`) / rust | 8 / `via_bias_half` | 42,345 / 38,330,962 |
| `tigard` | Before | 845 | 1866 | — | — | — | python / — | 1 / — | 79,871 / 100,000,000 |
| `tigard` | After | 21 | 2627 | — | — | — | rust / — | 8 / `fewest_pins_wide_first` | 100,000 / 34,360,958 |
| `esp32_devkit_lipo` | Before | 1060 | 1249 | — | — | — | python / — | 1 / — | 100,000 / 46,812,026 |
| `esp32_devkit_lipo` | After | 1230 | 2953 | — | — | — | rust / — | 8 / `escape_first` | 100,000 / 39,691,958 |
| `stickhub` | Before | 1277 | 1575 | — | — | — | python / — | 1 / — | 100,000 / 40,152,427 |
| `stickhub` | After | 1186 | 2388 | — | — | — | python (`copper_or_mask_text`) / — | 8 / `via_bias_2x` | 100,000 / 34,453,952 |
| `esp_prog` | Before | 645 | 0 | — | — | — | python / — | 1 / — | 0 / 6,891 |
| `esp_prog` | After | 8 | 1 | — | — | — | rust / — | 8 / `fewest_pins_wide_first` | 0 / 417 |
| `sonde_u` | Before | 864 | 229 | 2157 | — | 31 | python / python | 1 / — | 10,401 / 5,200,617 |
| `sonde_u` | After | 933 | 613 | 2809 | 448 | 30 | python (`copper_or_mask_text`) / rust | 8 / `via_bias_2x` | 9,793 / 6,052,930 |
| `esp_prog_fabrules` | Before | 825 | 0 | — | — | — | python / — | 1 / — | 0 / 6,502 |
| `esp_prog_fabrules` | After | 11 | 2 | — | — | — | rust / — | 8 / `fewest_pins_wide_first` | 0 / 417 |
| `tigard_fabrules` | Before | 816 | 1931 | 2597 | — | 35 | python / python | 1 / — | 89,824 / 70,688,436 |
| `tigard_fabrules` | After | 27 | 2884 | 859 | — | 30 | rust / rust | 8 / `baseline` | 89,824 / 70,650,324 |

Note on `esp32_devkit_lipo`: `export_backend` is `rust`; because it has 3 copper
zones, Rust `export` runs `kicad-cli pcb drc --refill-zones --save-board` before
parsing the fresh fills (`1230 ms`), and reuses that fill in `apply` when
routing succeeds. In an earlier idle-host run (`ebfc18c`, `load1` ~6.6),
`tigard_fabrules` finished in `2.7s` (`native_export` `24 ms`, `rust_route`
`1801 ms`, `native_apply_validate` `796 ms`), `complex_hierarchy` in `3.6s`,
and `esp32_devkit_lipo` `native_export` in `753 ms`.

## Determinism verification (`--threads 8`, 3 repeated runs)

| Board | Repeats | Unique board SHA-256 | Winning arm | Expanded / work | Tracks / vias |
| --- | ---: | ---: | --- | --- | --- |
| `flat_hierarchy` | 3 | 1 (`83f4b22aad7ea6fb...`) | `via_bias_half` | 42,345 / 38,330,962 | 390 / 10 |
| `complex_hierarchy` | 3 | 1 (`31f2171c9d802433...`) | `escape_first` | 8,993 / 4,901,625 | 321 / 0 |
| `tigard_fabrules` | 3 | 1 (`239829202caee3f9...`) | `baseline` | 89,824 / 70,650,324 | 896 / 109 |
| `sonde_u` | 3 | 1 (`b56187dcb7e98fb7...`) | `via_bias_2x` | 9,793 / 6,052,930 | 228 / 3 |
