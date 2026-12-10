# House: Mutation Test and Contract Verification

## 1. Exercise Contract and Canonical Mapping

- **Contract** (`exercises/practice/house/.docs/instructions.md`, `.meta/config.json`, `test-house.bats`):
  - `house.awk` accepts `-v start=<n> -v end=<m>` with integer bounds `1 <= start <= end <= 12`.
  - Out-of-range inputs (`start < 1`, `end > 12`, `start > end`) print an error containing `"invalid"` to stderr and exit non-zero.
  - Each verse `v` prints `"This is "` followed by cumulative embedded phrases from `v` down to `1`, joined by single spaces and terminated with `"."`.
- **Canonical vs Bats mapping** (`.meta/tests.toml` -> `test-house.bats`):
  - `.meta/tests.toml` defines `14` canonical entries: `11` included and `3` excluded (`include = false` for `verse one`, `verse four`, and `verse five`).
  - `test-house.bats` contains `15` `@test` cases (`11` enabled canonical cases + `4` track-specific invalid-range checks `invalid verse 1..4`).
- **Three instructor-specified cases**:
  - `verse two - the malt that lay` -> UUID `ebc825ac-6e2b-4a5e-9afd-95732191c8da` (`start=2, end=2`)
  - `verse three - the rat that ate` -> UUID `1ed8bb0f-edb8-4bd1-b6d4-b64754fe4a60` (`start=3, end=3`)
  - `verse six - the cow with the crumpled horn` -> UUID `6312dc6f-ab0a-40c9-8a55-8d4e582beac4` (`start=6, end=6`)

## 2. Reference Validation

Using a temporary copy of `exercises/practice/house` with `.meta/example.awk` substituted for `house.awk` (leaving the repository learner stub untouched):
- `bin/validate_one_exercise exercises/practice/house` exits `0` (`15/15` Bats tests passed, `0` failed).
- The unmodified learner stub matches `git HEAD` and fails all `15/15` Bats tests (`"Implement this solution"`).

## 3. Mutation Experiments in `single_verse`

In `.meta/example.awk`, `single_verse(i, out)` builds a verse via `while (i--) out = out Phrase[i] (i ? " " : ".")`.
In separate scratch copies, one small semantic mutation was introduced inside `single_verse` per candidate verse while leaving all earlier verses and invalid-range checks unchanged:

| Candidate | Mutation in `single_verse` | Rejecting Existing Bats Test (UUID) | Smallest Rejecting Input | Passing Tests Preserved |
|---|---|---|---|---|
| **Verse 2** (`verse_2_omit_in`, primary) | Replace `Phrase[1]` (`"the malt that lay in"`) with `"the malt that lay"` (drops `"in"`) | `verse two - the malt that lay` (`ebc825ac-6e2b-4a5e-9afd-95732191c8da`) | `start=2, end=2` | Verse `1` (`start=1, end=1`) and `invalid verse 1..4` (`4/15` pass, `11/15` fail) |
| **Verse 3** (`verse_3_wrong_verb`) | Replace `Phrase[2]` (`"the rat that ate"`) with `"the rat that killed"` (wrong verb) | `verse three - the rat that ate` (`1ed8bb0f-edb8-4bd1-b6d4-b64754fe4a60`) | `start=3, end=3` | Verses `1..2`, `verse two`, and `invalid verse 1..4` (`5/15` pass, `10/15` fail) |
| **Verse 6** (`verse_6_omit_tossed`) | Replace `Phrase[5]` (`"the cow with the crumpled horn that tossed"`) with `"the cow with the crumpled horn"` (drops `"that tossed"`) | `verse six - the cow with the crumpled horn` (`6312dc6f-ab0a-40c9-8a55-8d4e582beac4`) | `start=6, end=6` | Verses `1..5`, `verse two`, `verse three`, and `invalid verse 1..4` (`6/15` pass, `9/15` fail) |

### Primary Mutant Detail (`verse_2_omit_in`)

- **Why semantically wrong**: Verse 2 must link `"the malt that lay in"` into `"the house that Jack built."`. Dropping `"in"` produces ungrammatical output (`"...that lay the house..."`) across verse 2 and every higher cumulative verse.
- **Distinguishing input (`start=2, end=2`)**:
  - **Original expected output**: `This is the malt that lay in the house that Jack built.`
  - **Mutated actual output**: `This is the malt that lay the house that Jack built.`
- **Smallest-input justification**: `start=1, end=1` (`This is the house that Jack built.`) is unaffected because verse 1 never evaluates `Phrase[1]`. Therefore `start=2, end=2` is the smallest specification-valid input that exposes the verse-2 defect (`verse two - the malt that lay`). Similarly, `start=3, end=3` and `start=6, end=6` are the smallest inputs exposing the verse-3 and verse-6 defects respectively.

## 4. Test Gap Assessment

No additional Bats test was required: all three mutations are caught directly by existing enabled tests in `test-house.bats`, so no proposed test needed to be added.

## 5. Reproduction and Limitations

- **Run automated check and save evidence**:
  `python3 work/R06-T003/check.py`
- **Limitation**: `bin/validate_one_exercise` uses Bash 4+ `readarray`, so on macOS it requires Homebrew `bash` (`5.x`) ahead of `/bin/bash` (`3.2.57`) on `PATH` (handled automatically by `work/R06-T003/check.py`).
