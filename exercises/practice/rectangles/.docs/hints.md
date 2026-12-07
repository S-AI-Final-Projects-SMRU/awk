# Hints

## Maintained Exercise Files

The exercise configuration in `.meta/config.json` maps the files inside `exercises/practice/rectangles/` as follows:

- **Learner stub** (`files.solution[0]`): `rectangles.awk` — the starter file you edit locally.
- **Test suite** (`files.test[0]`): `test-rectangles.bats` — the Bats tests invoked against `rectangles.awk` (generated from `.meta/template.j2` and `.meta/tests.toml`).
- **Maintained reference** (`files.example[0]`): `.meta/example.awk` — the track reference solution used only during automated validation.
- **Metadata configuration**: `.meta/config.json` (file roles) and `.meta/tests.toml` (canonical case selection synced by `configlet`).
- **Generated validation artifacts**: temporary copies created by `bin/validate_one_exercise` and coursework reports under `work/R06-T008/` (`evidence.json`, `summary.txt`).

## How the Test Runner Uses Metadata

1. Local runs with `bats test-rectangles.bats` invoke `gawk -f rectangles.awk` directly against your learner stub (only the first test runs unless `BATS_RUN_SKIPPED=true` is set or skip lines are removed).
2. Track validation (`bin/validate_one_exercise exercises/practice/rectangles`) reads `.meta/config.json` via `jq`, copies `.meta/example.awk` over `rectangles.awk` inside a separate `mktemp -d` directory together with `test-rectangles.bats` and `bats-extra.bash`, and runs `BATS_RUN_SKIPPED=true bats test-rectangles.bats` without touching your working-tree `rectangles.awk`.

## Solving Tips

- Input diagrams are rectangular grids of ASCII characters (`+` corners, `-` horizontal edges, `|` vertical edges, and spaces).
- Be sure to handle empty inputs (`no rows` and `no columns`) as well as inputs with no `+` corners (`no rectangles`), all of which must output `0`.
