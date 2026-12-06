# Variable Length Quantity: Canonical Test Decisions

Review of the 31 canonical cases in `exercises/practice/variable-length-quantity/.meta/tests.toml`.
All 31 canonical entries omit `include` (meaning `include = true` per `tests.toml` and `bin/generate_tests`) and have zero exclusions.
`exercises/practice/variable-length-quantity/test-variable-length-quantity.bats` implements all 31 canonical cases (23 encode, 8 decode) plus one track-specific error test (`invalid subcommand`).

## Test and Reference Context

- **Maintained reference**: `exercises/practice/variable-length-quantity/.meta/example.awk`
  Uses `SHIFT = 7`, `MSB = 128` (`0x80`), and `MASK = 127` (`0x7F`).
  Encoding parses each hexadecimal field with `strtonum("0x" $i)`, extracts 7-bit chunks via `and(n, MASK)`, sets the continuation bit on preceding bytes with `or(..., msb)`, shifts via `rshift(n, SHIFT)`, formats bytes with `sprintf("%02X", byte)`, and restores big-endian order with `reverse()` and `join()`.
- **Skip directives**: In `test-variable-length-quantity.bats`, only `encode zero` has `#[[ $BATS_RUN_SKIPPED == "true" ]] || skip` commented out, while the remaining 31 tests check `[[ $BATS_RUN_SKIPPED == "true" ]] || skip`. This is the track's standard starter-test convention (`bin/validate_one_exercise` requires `num_skip_comments == 1`), not a canonical exclusion. All 32 tests pass when `BATS_RUN_SKIPPED=true`.

## Summary Mapping

| UUID | Bats Test | Include | Rationale |
|---|---|---|---|
| `35c9db2e-f781-4c52-b73b-8e76427defd0` | `encode zero` | `true` (omitted) | `strtonum("0x00")` is `0`; the `do ... while (n > 0)` loop runs once with `and`/`or`/`sprintf` and `rshift(0, 7) == 0` to emit `"00"`. |
| `be44d299-a151-4604-a10e-d4b867f41540` | `encode arbitrary single byte` | `true` (omitted) | `strtonum("0x40")` (`64`) fits in 7 bits (`rshift(64, 7) == 0`), emitting `"40"` with bit 7 clear via `or(and(64, 127), 0)`. |
| `890bc344-cb80-45af-b316-6806a6971e81` | `encode asymmetric single byte` | `true` (omitted) | `strtonum("0x53")` (`83`) fits in 7 bits (`rshift(83, 7) == 0`), emitting `"53"` and catching single-byte bit-order or nibble-swap bugs. |

## Investigated UUIDs

### `35c9db2e-f781-4c52-b73b-8e76427defd0`

- **Description**: `Encode a series of integers, producing a series of bytes. -> zero`
- **Bats test**: `encode zero` (`action=encode`, input `"00"`, expected `"00"`)
- **Decision**: Keep included (`include` omitted -> `true`). Neither unsupported nor a `reimplements` replacement case.
- **Rationale**:
  `strtonum("0x00")` evaluates to `0`. Because `.meta/example.awk` uses a post-test `do { ... } while (n > 0)` loop (starting with `msb = 0`), the first iteration always executes: `and(0, 127)` is `0`, `or(0, 0)` is `0`, `sprintf("%02X", 0)` emits `"00"`, and `rshift(0, 7)` is `0`, terminating the loop. A pre-test `while (n > 0)` loop would emit no output for `00`, so retaining this case tests the zero boundary directly.
- **Verification**:
  - `gawk -f variable-length-quantity.awk -v action=encode <<< "00"` returns exit code `0` and stdout `00`.
  - `encode zero` passes in `bats test-variable-length-quantity.bats` both with and without `BATS_RUN_SKIPPED=true`.

### `be44d299-a151-4604-a10e-d4b867f41540`

- **Description**: `Encode a series of integers, producing a series of bytes. -> arbitrary single byte`
- **Bats test**: `encode arbitrary single byte` (`action=encode`, input `"40"`, expected `"40"`)
- **Decision**: Keep included (`include` omitted -> `true`). Neither unsupported nor a `reimplements` replacement case.
- **Rationale**:
  `strtonum("0x40")` evaluates to decimal `64` (`0b01000000`). On the first iteration with `msb = 0`, `and(64, 127)` yields `64`, `or(64, 0)` keeps bit 7 clear, `sprintf("%02X", 64)` formats `"40"`, and `rshift(64, 7)` evaluates to `0`, ending the `do ... while (n > 0)` loop after one byte. This verifies non-zero single-byte encoding without setting `MSB` (`128`).
- **Verification**:
  - `gawk -f variable-length-quantity.awk -v action=encode <<< "40"` returns exit code `0` and stdout `40`.
  - `encode arbitrary single byte` passes under `BATS_RUN_SKIPPED=true bats test-variable-length-quantity.bats`.

### `890bc344-cb80-45af-b316-6806a6971e81`

- **Description**: `Encode a series of integers, producing a series of bytes. -> asymmetric single byte`
- **Bats test**: `encode asymmetric single byte` (`action=encode`, input `"53"`, expected `"53"`)
- **Decision**: Keep included (`include` omitted -> `true`). Neither unsupported nor a `reimplements` replacement case.
- **Rationale**:
  `strtonum("0x53")` evaluates to decimal `83` (`0b01010011`). On the first iteration with `msb = 0`, `and(83, 127)` yields `83`, `or(83, 0)` keeps bit 7 clear, `sprintf("%02X", 83)` formats `"53"`, and `rshift(83, 7)` evaluates to `0`. Unlike symmetric or single-bit values (`00`, `40`), `53` has an asymmetric bit pattern within 7 bits, catching bit-order or nibble-swap errors.
- **Verification**:
  - `gawk -f variable-length-quantity.awk -v action=encode <<< "53"` returns exit code `0` and stdout `53`.
  - `encode asymmetric single byte` passes under `BATS_RUN_SKIPPED=true bats test-variable-length-quantity.bats`.
