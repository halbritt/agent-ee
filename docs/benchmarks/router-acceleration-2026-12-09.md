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
| `kicad-route` commit | `a36247663b2809168a5bd5a939d12cb340e6c72d` (`main`) | `ba1550b78d1acc7dca368e5ba01122a70f62691b` (`wt/m3-bridge`) |
| `kicad-route-engine` SHA-256 | `c3e940812b09ec007aee8e21b292db236f1b4c4415f30cade27c80ddb3c2f2e2` | `45c23214e4d38cb449d91cd6c0782203f5bd286ec8a3b9445aefbef354ed9d02` |
| `agent-ee` commit | `a2bfab4a8cdcdc8a778deb70067440b14c96cbc6` (`main`) | `772cc443` (`wt/m5-benchmarks` on M4 `8bf3bfbc`) |
| Flags (`board_route_argv`) | single-threaded default, Python bridge | `--threads auto` (resolved to `8`), `--bridge-mode auto` |
| Host / toolchain | `proximal` (i5-11400F, 6C/12T), `rustc 1.99.1`, `kicad-cli` / `pcbnew` `10.0.8`, Python `3.14.4` | same |
| Raw runs (`KRT_BENCH_RUNS`) | `~/.local/share/agent-ee/router-accel-before-20261209/` | `~/.local/share/agent-ee/router-accel-after-20261209/` |

Host load note: BEFORE ran serially at host `load1` 6.59 (`psi_cpu` 2.15); AFTER
ran serially at `load1` 14.02 (`psi_cpu` 6.19).

## Result in brief

- **No regression on passing boards (2 of 6 chosen, 1 of 2 stated-fab-rules, plus `sonde_u`)**:
  `complex_hierarchy`, `flat_hierarchy`, `tigard_fabrules`, and `sonde_u` all
  pass with `0` open connections and `0` introduced DRC errors under each
  board's own rules.
- **Wall-clock speedups across all passing chosen and fab-rules boards**:
  - `tigard_fabrules`: `5.5s -> 2.6s` (**2.1x faster**; `native_export` `816 -> 23 ms`,
    `rust_route` `1931 -> 1702 ms`, `native_apply_validate` `2597 -> 712 ms`;
    `rust`/`rust`, identical `109` vias, `1884.41 mm`, `work_used` `70,688,436 -> 70,688,438`).
  - `flat_hierarchy`: `14.2s -> 10.1s` (**1.4x faster**; `native_apply_validate`
    `9477 -> 4903 ms`), and track length improved `1543.70 mm -> 1526.04 mm`
    (`-17.66 mm`, same `10` vias, `via_bias_half` winning arm).
  - `complex_hierarchy`: `4.7s -> 3.6s` (`native_apply_validate` `3310 -> 2242 ms`;
    `python`/`rust`, identical `0` vias, `1057.49 mm`).
  - `esp_prog` / `esp_prog_fabrules`: `native_export` dropped `645 -> 14 ms` and
    `825 -> 8 ms` (`46–103x` faster), cutting unroutable wall time `0.8–1.0s -> 0.1–0.2s`.
  - `tigard`: `native_export` dropped `845 -> 31 ms` (`27x` faster).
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
| `complex_hierarchy` | After | `complete` (0) | 0 | 0 (0) | 0 | 1057.49 | 3.6 | 1.383 |
| `flat_hierarchy` | Before | `complete` (0) | 0 | 2 (0) | 10 | 1543.70 | 14.2 | 2.346 |
| `flat_hierarchy` | After | `complete` (0) | 0 | 2 (0) | 10 | 1526.04 | 10.1 | 2.183 |
| `tigard` | Before | `work_exhausted` (5) | — | — | — | — | 2.8 | — |
| `tigard` | After | `budget_exhausted` (4) | — | — | — | — | 3.2 | — |
| `esp32_devkit_lipo` | Before | `budget_exhausted` (4) | — | — | — | — | 2.4 | — |
| `esp32_devkit_lipo` | After | `budget_exhausted` (4) | — | — | — | — | 3.4 | — |
| `stickhub` | Before | `budget_exhausted` (4) | — | — | — | — | 3.0 | — |
| `stickhub` | After | `budget_exhausted` (4) | — | — | — | — | 3.5 | — |
| `esp_prog` | Before | `unroutable` (3) | — | — | — | — | 0.8 | — |
| `esp_prog` | After | `unroutable` (3) | — | — | — | — | 0.2 | — |
| `sonde_u` | Before | `complete` (0) | 0 | 36 (0) | 2 | 512.10 | 3.4 | 0.991 |
| `sonde_u` | After | `complete` (0) | 0 | 36 (0) | 3 | 526.08 | 4.3 | 1.592 |
| `esp_prog_fabrules` | Before | `unroutable` (3) | — | — | — | — | 1.0 | — |
| `esp_prog_fabrules` | After | `unroutable` (3) | — | — | — | — | 0.1 | — |
| `tigard_fabrules` | Before | `complete` (0) | 0 | 6 (0) | 109 | 1884.41 | 5.5 | 0.873 |
| `tigard_fabrules` | After | `complete` (0) | 0 | 6 (0) | 109 | 1884.41 | 2.6 | 0.929 |

## Phase timing breakdown and bridge / portfolio telemetry

| Board | Side | `native_export` (ms) | `rust_route` (ms) | `native_apply_validate` (ms) | `rust_refill_repair` (ms) | `final_publish` (ms) | `export` / `apply` backend (fallback) | Threads / winning arm | Expanded / work |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | --- | --- |
| `complex_hierarchy` | Before | 1025 | 238 | 3310 | — | 30 | python / python | 1 / — | 8,993 / 4,968,928 |
| `complex_hierarchy` | After | 827 | 361 | 2242 | — | 29 | python (`copper_or_mask_text`) / rust | 8 / `escape_first` | 8,993 / 4,901,625 |
| `flat_hierarchy` | Before | 1322 | 1371 | 9477 | 1827 | 37 | python / python | 1 / — | 46,900 / 38,716,682 |
| `flat_hierarchy` | After | 1113 | 1698 | 4903 | 2131 | 33 | python (`copper_or_mask_text`) / rust | 8 / `via_bias_half` | 42,345 / 38,330,962 |
| `tigard` | Before | 845 | 1866 | — | — | — | python / — | 1 / — | 79,871 / 100,000,000 |
| `tigard` | After | 31 | 3099 | — | — | — | rust / — | 8 / `fewest_pins_wide_first` | 100,000 / 34,360,958 |
| `esp32_devkit_lipo` | Before | 1060 | 1249 | — | — | — | python / — | 1 / — | 100,000 / 46,812,026 |
| `esp32_devkit_lipo` | After | 873 | 2420 | — | — | — | rust / — | 8 / `escape_first` | 100,000 / 39,721,451 |
| `stickhub` | Before | 1277 | 1575 | — | — | — | python / — | 1 / — | 100,000 / 40,152,427 |
| `stickhub` | After | 908 | 2484 | — | — | — | python (`copper_or_mask_text`) / — | 8 / `via_bias_2x` | 100,000 / 34,484,150 |
| `esp_prog` | Before | 645 | 0 | — | — | — | python / — | 1 / — | 0 / 6,891 |
| `esp_prog` | After | 14 | 1 | — | — | — | rust / — | 8 / `fewest_pins_wide_first` | 0 / 417 |
| `sonde_u` | Before | 864 | 229 | 2157 | — | 31 | python / python | 1 / — | 10,401 / 5,200,617 |
| `sonde_u` | After | 697 | 430 | 2641 | 311 | 46 | python (`copper_or_mask_text`) / rust | 8 / `via_bias_2x` | 9,793 / 6,053,938 |
| `esp_prog_fabrules` | Before | 825 | 0 | — | — | — | python / — | 1 / — | 0 / 6,502 |
| `esp_prog_fabrules` | After | 8 | 1 | — | — | — | rust / — | 8 / `fewest_pins_wide_first` | 0 / 417 |
| `tigard_fabrules` | Before | 816 | 1931 | 2597 | — | 35 | python / python | 1 / — | 89,824 / 70,688,436 |
| `tigard_fabrules` | After | 23 | 1702 | 712 | — | 35 | rust / rust | 8 / `baseline` | 89,824 / 70,688,438 |

Note on `esp32_devkit_lipo`: `export_backend` is `rust`; because it has 3 copper
zones, Rust `export` runs `kicad-cli pcb drc --refill-zones --save-board` before
parsing the fresh fills (`873 ms`), and reuses that fill in `apply` when
routing succeeds.

## Determinism verification (`--threads 8`, 3 repeated runs)

| Board | Repeats | Unique board SHA-256 | Winning arm | Expanded / work | Tracks / vias |
| --- | ---: | ---: | --- | --- | --- |
| `flat_hierarchy` | 3 | 1 (`83f4b22aad7ea6fb...`) | `via_bias_half` | 42,345 / 38,330,962 | 390 / 10 |
| `complex_hierarchy` | 3 | 1 (`31f2171c9d802433...`) | `escape_first` | 8,993 / 4,901,625 | 321 / 0 |
| `tigard_fabrules` | 3 | 1 (`239829202caee3f9...`) | `baseline` | 89,824 / 70,688,438 | 896 / 109 |
| `sonde_u` | 3 | 1 (`b56187dcb7e98fb7...`) | `via_bias_2x` | 9,793 / 6,053,938 | 228 / 3 |

## Follow-up: refill-aware portfolio selection and multi-core search upgrades — 2026-12-10

Serial rerun on `proximal` reusing the exact same prepared `route-in/` inputs
(`bench.py reuse` from `~/.local/share/agent-ee/router-accel-after-20261209/`
into `~/.local/share/agent-ee/router-accel-20261210/`) at host `load1`
`13.78 -> 14.51`:

- `kicad-route` commit: `7cdca4fa6771ff416448b7de0136f550ed294b9a` (rebased cleanly from `f427c0f78f015a337b8af52b892cb761965f8952` onto `c5c6c55431cd46bed03358c2b9566a8d7c3e4051`, zero `rust-engine` diff)
- `kicad-route-engine` SHA-256: `296178e4c3650a1ac3e4efea0d3c5b5b13690aedb5bcd44ad138f7f9206b9a87`
- Toolchain: `rustc 1.99.1`, `kicad-cli` / `pcbnew` `10.0.8`, Python `3.14.4`, `--threads auto` (`8`), `--bridge-mode auto`

### Result in brief (2026-12-10)

- **Refill-aware portfolio selection resolved the `sonde_u` zoned-board regression and improved `flat_hierarchy`**:
  - `sonde_u`: `3` vias / `526.08 mm` / `4.3 s` (with `311 ms` `rust_refill_repair`) -> **`2` vias / `507.85 mm` / `3.5 s`** (`0` refill repairs, `-1` via and `-18.23 mm` vs 2026-12-09 After; `-4.25 mm` vs single-thread Before; `fewest_pins_bidir_global`).
  - `flat_hierarchy`: `10` vias / `1526.04 mm` (`42,345` expansions) -> **`9` vias / `1511.48 mm`** (`27,470` expansions, `-1` via and `-14.56 mm` vs 2026-12-09 After; `-1` via and `-32.22 mm` vs single-thread Before; `via_bias_half`).
- **Passing set unchanged (2 of 6 chosen, 1 of 2 stated-fab-rules, plus `sonde_u`)**:
  `complex_hierarchy` (`0` vias, `1057.49 mm`, `3.4 s`), `flat_hierarchy` (`9` vias, `1511.48 mm`), `tigard_fabrules` (`109` vias, `1884.41 mm`, `3.7 s`), and `sonde_u` (`2` vias, `507.85 mm`, `3.5 s`) pass with `0` open connections and `0` introduced DRC errors.
- **Boards still failing under unchanged `100,000` expansion / `100,000,000` work limits**:
  `esp_prog` and `esp_prog_fabrules` remain `unroutable` (exit `3`, enclosed surface pad `U2-2` in `0.1 s`). `tigard`, `esp32_devkit_lipo`, and `stickhub` reach deeper partial completion without `work_exhausted` (`38.6M`, `41.8M`, and `25.1M` work at `100,000` expansions) but still hit `budget_exhausted` (exit `4`).
- **Determinism at `--threads 8`**: 3 repeated runs each on `flat_hierarchy`, `complex_hierarchy`, `tigard_fabrules`, and `sonde_u` produced `1` unique `.kicad_pcb` SHA-256 per board.

### Outcomes and phase telemetry (2026-12-10)

| Board | Status (exit) | Opens | DRC errors (new) | Vias | Track mm | Wall (s) | `native_export` / `rust_route` / `apply_validate` / `refill_repair` (ms) | Winning arm | Expanded / work |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | --- | --- |
| `complex_hierarchy` | `complete` (0) | 0 | 0 (0) | 0 | 1057.49 | 3.4 | 817 / 476 / 1922 / — | `baseline` | 8,993 / 4,968,928 |
| `flat_hierarchy` | `complete` (0) | 0 | 2 (0) | 9 | 1511.48 | 20.8 | 1072 / 2286 / 5775 / 2760 | `via_bias_half` | 27,470 / 39,342,774 |
| `tigard` | `budget_exhausted` (4) | — | — | — | — | 5.4 | 52 / 5128 / — / — | `fewest_pins_wide_first` | 100,000 / 38,616,137 |
| `esp32_devkit_lipo` | `budget_exhausted` (4) | — | — | — | — | 3.2 | 822 / 2238 / — / — | `fewest_pins_bidir_global` | 100,000 / 41,785,430 |
| `stickhub` | `budget_exhausted` (4) | — | — | — | — | 3.8 | 887 / 2793 / — / — | `via_bias_half` | 100,000 / 25,122,079 |
| `esp_prog` | `unroutable` (3) | — | — | — | — | 0.1 | 8 / 0 / — / — | `fewest_pins_wide_first` | 0 / 417 |
| `sonde_u` | `complete` (0) | 0 | 36 (0) | 2 | 507.85 | 3.5 | 727 / 1152 / 1416 / — | `fewest_pins_bidir_global` | 8,983 / 4,298,040 |
| `esp_prog_fabrules` | `unroutable` (3) | — | — | — | — | 0.1 | 9 / 1 / — / — | `fewest_pins_wide_first` | 0 / 417 |
| `tigard_fabrules` | `complete` (0) | 0 | 6 (0) | 109 | 1884.41 | 3.7 | 32 / 2678 / 810 / — | `baseline` | 89,824 / 70,688,438 |

### Determinism verification (`--threads 8`, 3 repeated runs, 2026-12-10)

| Board | Repeats | Unique board SHA-256 | Winning arm | Expanded / work | Tracks / vias |
| --- | ---: | ---: | --- | --- | --- |
| `flat_hierarchy` | 3 | 1 (`dd409a939c913731...`) | `via_bias_half` | 27,470 / 39,295,334 | 375 / 9 |
| `complex_hierarchy` | 3 | 1 (`e9e7916523e626a5...`) | `baseline` | 8,993 / 4,968,928 | 321 / 0 |
| `tigard_fabrules` | 3 | 1 (`239829202caee3f9...`) | `baseline` | 89,824 / 70,688,438 | 896 / 109 |
| `sonde_u` | 3 | 1 (`4967d6fdc6bcde4a...`) | `fewest_pins_bidir_global` | 8,983 / 4,298,040 | 219 / 2 |
