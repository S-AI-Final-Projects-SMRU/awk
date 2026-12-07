# Rectangles: Maintained File Map and Runner Validation

## 1. File-Role Map

Metadata in `exercises/practice/rectangles/.meta/config.json` declares the exercise's three core file roles (with `files.editor` omitted / empty):

| Role | Config Key | Relative Path | Maintenance Status |
|---|---|---|---|
| Learner stub | `files.solution[0]` | `exercises/practice/rectangles/rectangles.awk` | Maintained stub (remains unsolved) |
| Test suite | `files.test[0]` | `exercises/practice/rectangles/test-rectangles.bats` | Generated via `bin/generate_tests` from `.meta/template.j2` + `.meta/tests.toml` |
| Reference implementation | `files.example[0]` | `exercises/practice/rectangles/.meta/example.awk` | Manually maintained reference |
| Metadata configuration | — | `exercises/practice/rectangles/.meta/config.json` | Manually maintained metadata |
| Canonical selection | — | `exercises/practice/rectangles/.meta/tests.toml` | Synced via `configlet sync` (`14` included, `0` excluded) |
| Validation evidence | — | `work/R06-T008/{check.py,evidence.json,summary.txt}` | Coursework verification artifacts (kept out of upstream PRs) |

## 2. How the Runner Locates and Executes Files

`bin/validate_one_exercise exercises/practice/rectangles`:

1. Changes into `exercises/practice/rectangles` and reads `./.meta/config.json` with `jq`.
2. Extracts `stub` (`files.solution[0]` -> `rectangles.awk`), `tests` (`files.test[0]` -> `test-rectangles.bats`), `solution` (`files.example[0]` -> `.meta/example.awk`), and optional `editor_files` (`files.editor[]?`).
3. Verifies `test-rectangles.bats` has exactly one commented `# [[ $BATS_RUN_SKIPPED == "true" ]] || skip` directive.
4. Creates an isolated `mktemp -d` directory, copies `.meta/example.awk` to `rectangles.awk` inside that temporary directory alongside `test-rectangles.bats` and `bats-extra.bash`, and executes `BATS_RUN_SKIPPED=true bats test-rectangles.bats`.

## 3. Reproducible Verification Commands

- Path/configuration checker and runner check:
  `python3 tools/course_checks/r06-t008.py`
- Full coursework check with saved evidence:
  `python3 work/R06-T008/check.py`
- Direct track validator (requires Bash 4+ on `PATH` for `readarray`):
  `bin/validate_one_exercise exercises/practice/rectangles`
