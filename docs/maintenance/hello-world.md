# Hello World: Isolated Reference Validation

## 1. Exercise Files and Starter Protection

Inside `exercises/practice/hello-world/`:

- **Learner stub**: `hello-world.awk` (`BEGIN {print "Goodbye, Mars!"}`) — deliberately unsolved so learners start with a failing test.
- **Maintained reference**: `.meta/example.awk` (`BEGIN {print "Hello, World!"}`).
- **Test suite**: `test-hello-world.bats` (`@test "Say Hi!"`, generated from `.meta/template.j2` and `.meta/tests.toml`).
- **Metadata configuration**: `.meta/config.json` declares `solution`, `test`, and `example`; `.meta/tests.toml` defines `1` enabled canonical case (`Say Hi!`, `0` exclusions).

Unlike multi-test practice exercises, `test-hello-world.bats` contains no `skip` directive (`bin/validate_one_exercise` explicitly skips the `num_skip_comments == 1` check when `exercise == "hello-world"`).

## 2. Isolated Runner Command

Run the isolated runner directly or via the coursework check script:

```sh
python3 tools/course_checks/r06-t009.py
python3 work/R06-T009/check.py
```

`tools/course_checks/r06-t009.py`:

1. Resolves `solution`, `test`, and `example` from `.meta/config.json` and verifies all declared paths remain inside the exercise directory.
2. Parses `.meta/tests.toml` with `tomllib` to derive the enabled case count dynamically and rejects empty (`0`-test) selections.
3. Hashes `hello-world.awk` and `.meta/example.awk` (SHA-256) before execution.
4. Copies the exercise (including `.meta/` and `.docs/`) and `bin/` into a fresh temporary directory, substitutes `.meta/example.awk` into `hello-world.awk` only inside that temporary copy, and runs `bats` plus `bin/validate_one_exercise exercises/practice/hello-world`.
5. Parses Bats TAP output dynamically (`planned`, `ran`, `passed`, `failed`, `skipped`) and fails non-zero on any child failure, assertion failure, unexpected skip, or zero-test run.
6. Cleans up the temporary directory and re-verifies SHA-256 hashes in a `finally` block.

## 3. Tool Requirements

- **GNU AWK (`gawk`)**
- **Bats (`bats`)**
- **GNU Bash 4+** ahead of macOS `/bin/bash` (`3.2.57`) on `PATH` (for `readarray` in `bin/validate_one_exercise`, e.g., `/opt/homebrew/bin/bash`)
- **`jq`** (used by `bin/validate_one_exercise`)
- **Python 3.11+** (uses standard-library `tomllib`, `subprocess`, `tempfile`, `pathlib`, `hashlib`)
