#!/usr/bin/env python3
"""Validate saddle-points readability refactor and before/after behavior."""

import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib

EXERCISE_REL = pathlib.Path("exercises/practice/saddle-points")

BASELINE_CASES = [
    ("3e374e63-a2e0-4530-a39a-d53c560382bd", "Can identify single saddle point"),
    ("6b501e2b-6c1f-491f-b1bb-7f278f760534", "Can identify that empty matrix has no saddle points"),
    ("8c27cc64-e573-4fcb-a099-f0ae863fb02f", "Can identify lack of saddle points when there are none"),
]


def preferred_env() -> dict[str, str]:
    """Build environment with Homebrew bin paths first so bash 4+ is used."""
    env = os.environ.copy()
    path_parts = [p for p in env.get("PATH", "").split(os.pathsep) if p]
    ordered: list[str] = []
    for prefix in ("/opt/homebrew/bin", "/usr/local/bin"):
        if pathlib.Path(prefix).is_dir() and prefix not in ordered:
            ordered.append(prefix)
    for part in path_parts:
        if part not in ordered:
            ordered.append(part)
    env["PATH"] = os.pathsep.join(ordered)
    return env


def load_paths(exercise_dir: pathlib.Path) -> tuple[pathlib.Path, pathlib.Path, pathlib.Path]:
    """Resolve solution, test, and example paths from .meta/config.json."""
    config_path = exercise_dir / ".meta" / "config.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    files = config["files"]
    example_list = files.get("example") or files.get("exemplar")
    if not example_list:
        raise KeyError("Missing example/exemplar entry in .meta/config.json")
    return (
        pathlib.Path(files["solution"][0]),
        pathlib.Path(files["test"][0]),
        pathlib.Path(example_list[0]),
    )


def count_tests_toml(tests_toml_path: pathlib.Path) -> dict[str, int]:
    """Parse tests.toml via tomllib and count included/excluded cases."""
    with tests_toml_path.open("rb") as fh:
        data = tomllib.load(fh)

    included = sum(1 for details in data.values() if details.get("include", True))
    excluded = len(data) - included

    for uuid, expected_desc in BASELINE_CASES:
        if uuid not in data:
            raise RuntimeError(f"Missing baseline UUID {uuid} in {tests_toml_path}")
        if not data[uuid].get("include", True):
            raise RuntimeError(f"Baseline UUID {uuid} unexpectedly excluded")
        if data[uuid].get("description") != expected_desc:
            raise RuntimeError(
                f"Description mismatch for {uuid}: {data[uuid].get('description')!r} != {expected_desc!r}"
            )

    return {"included": included, "excluded": excluded, "total": len(data)}


def parse_bats_cases(bats_path: pathlib.Path) -> list[dict[str, str]]:
    """Extract @test names, expected outputs, and stdin matrices from test-saddle-points.bats."""
    content = bats_path.read_text(encoding="utf-8")
    pattern = re.compile(
        r'@test\s+"([^"]+)"\s+\{.*?'
        r'expected=\$\(cat <<END_EXPECT\n(.*?)END_EXPECT\n\).*?'
        r'run gawk -f [^\s]+ <<END_INPUT\n(.*?)END_INPUT',
        re.DOTALL,
    )
    cases = []
    for match in pattern.finditer(content):
        name, expected, matrix_input = match.groups()
        cases.append(
            {
                "name": name,
                "expected": expected.rstrip("\n"),
                "input": matrix_input,
            }
        )
    if not cases:
        raise RuntimeError(f"Failed to parse any test cases from {bats_path}")
    return cases


def get_tool_versions(env: dict[str, str]) -> dict[str, str]:
    """Collect versions of python, gawk, bats, jq, and bash."""
    commands = {
        "python": [sys.executable, "--version"],
        "gawk": ["gawk", "--version"],
        "bats": ["bats", "--version"],
        "jq": ["jq", "--version"],
        "bash": ["bash", "--version"],
    }
    versions: dict[str, str] = {}
    for name, cmd in commands.items():
        res = subprocess.run(cmd, env=env, text=True, capture_output=True)
        if res.returncode != 0:
            raise RuntimeError(f"Failed to query {name} version: {res.stderr.strip()}")
        lines = (res.stdout or res.stderr).strip().splitlines()
        versions[name] = lines[0] if lines else "unknown"
    return versions


def parse_bats_tap(stdout: str, expected_total: int) -> dict[str, object]:
    """Parse Bats TAP output and assert non-zero execution with no failures or skips."""
    lines = stdout.splitlines()
    plan_count = 0
    for line in lines:
        match = re.fullmatch(r"1\.\.(\d+)", line.strip())
        if match:
            plan_count = int(match.group(1))
            break

    ok_lines = [line for line in lines if line.startswith("ok ")]
    not_ok_lines = [line for line in lines if line.startswith("not ok ")]
    skipped_lines = [line for line in ok_lines if "# skip" in line]
    ran_count = len(ok_lines) + len(not_ok_lines)
    return {
        "planned": plan_count,
        "ran": ran_count,
        "passed": len(ok_lines),
        "failed": len(not_ok_lines),
        "skipped": len(skipped_lines),
        "expected_total": expected_total,
        "ok_lines": ok_lines,
    }


def run_checked(
    cmd: list[str],
    *,
    cwd: pathlib.Path,
    env: dict[str, str],
    stdin: str | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a subprocess and require exit status 0."""
    res = subprocess.run(cmd, cwd=cwd, env=env, input=stdin, text=True, capture_output=True)
    if res.returncode != 0:
        raise RuntimeError(
            f"Command {cmd!r} failed with exit code {res.returncode}\n"
            f"stdout:\n{res.stdout}\n"
            f"stderr:\n{res.stderr}"
        )
    return res


def sha256_bytes(data: bytes) -> str:
    """Return lowercase hexadecimal SHA-256 digest of raw bytes."""
    return hashlib.sha256(data).hexdigest()


def resolve_git_baseline(repo_root: pathlib.Path, env: dict[str, str]) -> dict[str, object]:
    """Resolve current branch/HEAD, merge-base against main target, and working-tree cleanliness."""
    head_sha = run_checked(["git", "rev-parse", "HEAD"], cwd=repo_root, env=env).stdout.strip()
    branch_name = run_checked(
        ["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_root, env=env
    ).stdout.strip()

    merge_base_ref = None
    merge_base_sha = None
    for candidate in ("upstream/main", "origin/main", "main"):
        exists = subprocess.run(
            ["git", "rev-parse", "--verify", "--quiet", candidate],
            cwd=repo_root,
            env=env,
            text=True,
            capture_output=True,
        )
        if exists.returncode != 0:
            continue
        mb_res = subprocess.run(
            ["git", "merge-base", "HEAD", candidate],
            cwd=repo_root,
            env=env,
            text=True,
            capture_output=True,
        )
        if mb_res.returncode == 0:
            merge_base_ref = candidate
            merge_base_sha = mb_res.stdout.strip()
            break

    if not merge_base_ref or not merge_base_sha:
        raise RuntimeError(
            "Could not resolve git merge-base against upstream/main, origin/main, or main"
        )

    status_res = run_checked(["git", "status", "--porcelain"], cwd=repo_root, env=env)
    dirty_paths = [line for line in status_res.stdout.splitlines() if line]
    return {
        "branch": branch_name,
        "head": head_sha,
        "merge_base_ref": merge_base_ref,
        "merge_base": merge_base_sha,
        "clean_working_tree": len(dirty_paths) == 0,
        "dirty_paths": dirty_paths,
    }


def verify_unsolved_stub(
    repo_root: pathlib.Path,
    exercise_dir: pathlib.Path,
    solution_rel: pathlib.Path,
    test_rel: pathlib.Path,
    expected_count: int,
    base_ref: str,
    merge_base_sha: str,
    env: dict[str, str],
) -> dict[str, object]:
    """Verify learner stub matches the merge-base commit and fails all Bats tests."""
    repo_solution_rel = (EXERCISE_REL / solution_rel).as_posix()
    base_res = subprocess.run(
        ["git", "show", f"{merge_base_sha}:{repo_solution_rel}"],
        cwd=repo_root,
        capture_output=True,
    )
    if base_res.returncode != 0:
        raise RuntimeError(
            f"Failed to read {merge_base_sha}:{repo_solution_rel}: {base_res.stderr.decode()}"
        )

    working_stub_bytes = (exercise_dir / solution_rel).read_bytes()
    matches_merge_base = working_stub_bytes == base_res.stdout
    if not matches_merge_base:
        raise RuntimeError(
            f"Learner stub {repo_solution_rel} differs from merge-base {merge_base_sha[:7]} ({base_ref})"
        )

    with tempfile.TemporaryDirectory(prefix="r06_t004_stub_") as tmpdir:
        temp_stub = pathlib.Path(tmpdir) / exercise_dir.name
        shutil.copytree(exercise_dir, temp_stub)
        bats_env = env.copy()
        bats_env["BATS_RUN_SKIPPED"] = "true"
        res = subprocess.run(
            ["bats", str(test_rel)],
            cwd=temp_stub,
            env=bats_env,
            text=True,
            capture_output=True,
        )

    counts = parse_bats_tap(res.stdout, expected_count)
    has_msg = "Implement this solution" in res.stdout
    if (
        res.returncode == 0
        or counts["ran"] == 0
        or counts["failed"] != expected_count
        or counts["passed"] != 0
        or not has_msg
    ):
        raise RuntimeError(
            f"Expected unsolved stub to fail all {expected_count} tests, got rc={res.returncode}, counts={counts}"
        )

    print(
        f"[PASS] learner stub check: matches merge-base {merge_base_sha[:7]} ({base_ref}) and fails "
        f"{counts['failed']}/{expected_count} Bats tests (rc={res.returncode})"
    )
    return {
        "base_ref": base_ref,
        "merge_base": merge_base_sha,
        "sha256": sha256_bytes(working_stub_bytes),
        "matches_merge_base": matches_merge_base,
        "bats_returncode": res.returncode,
        "bats_planned": counts["planned"],
        "bats_ran": counts["ran"],
        "bats_passed": counts["passed"],
        "bats_failed": counts["failed"],
        "has_unimplemented_message": has_msg,
    }


def run_reference_suite(
    label: str,
    reference_bytes: bytes,
    repo_root: pathlib.Path,
    exercise_dir: pathlib.Path,
    solution_rel: pathlib.Path,
    test_rel: pathlib.Path,
    cases: list[dict[str, str]],
    env: dict[str, str],
) -> dict[str, object]:
    """Run direct gawk cases, Bats, and validate_one_exercise in a fresh temporary copy."""
    expected_count = len(cases)
    with tempfile.TemporaryDirectory(prefix=f"r06_t004_{label}_") as tmpdir:
        temp_root = pathlib.Path(tmpdir)
        temp_exercise = temp_root / EXERCISE_REL
        shutil.copytree(exercise_dir, temp_exercise)
        shutil.copytree(repo_root / "bin", temp_root / "bin")

        for dotdir in (".meta", ".docs"):
            if not (temp_exercise / dotdir).is_dir():
                raise RuntimeError(f"{label}: missing copied hidden directory {dotdir}")

        (temp_exercise / solution_rel).write_bytes(reference_bytes)

        per_case: list[dict[str, object]] = []
        for case in cases:
            res = run_checked(
                ["gawk", "-f", str(solution_rel)],
                cwd=temp_exercise,
                env=env,
                stdin=case["input"],
            )
            actual = res.stdout.rstrip("\n")
            if actual != case["expected"]:
                raise RuntimeError(
                    f"{label}: case {case['name']!r} output {actual!r} != expected {case['expected']!r}"
                )
            per_case.append(
                {
                    "name": case["name"],
                    "input": case["input"],
                    "expected": case["expected"],
                    "actual": actual,
                    "returncode": res.returncode,
                    "passed": True,
                }
            )

        bats_env = env.copy()
        bats_env["BATS_RUN_SKIPPED"] = "true"
        bats_res = run_checked(["bats", str(test_rel)], cwd=temp_exercise, env=bats_env)
        bats_counts = parse_bats_tap(bats_res.stdout, expected_count)
        if (
            bats_counts["ran"] == 0
            or bats_counts["planned"] != expected_count
            or bats_counts["passed"] != expected_count
            or bats_counts["failed"] != 0
            or bats_counts["skipped"] != 0
        ):
            raise RuntimeError(f"{label}: unexpected Bats counts {bats_counts}")

        for _, baseline_name in BASELINE_CASES:
            if not any(baseline_name in line for line in bats_counts["ok_lines"]):
                raise RuntimeError(f"{label}: baseline test {baseline_name!r} missing from Bats ok lines")

        val_cmd = ["bin/validate_one_exercise", str(EXERCISE_REL)]
        val_res = run_checked(val_cmd, cwd=temp_root, env=env)
        val_counts = parse_bats_tap(val_res.stdout, expected_count)
        if (
            val_counts["ran"] == 0
            or val_counts["passed"] != expected_count
            or val_counts["failed"] != 0
            or val_counts["skipped"] != 0
        ):
            raise RuntimeError(f"{label}: unexpected validate_one_exercise counts {val_counts}")

        temp_toml_counts = count_tests_toml(temp_exercise / ".meta" / "tests.toml")

    print(
        f"[PASS] {label} reference: {bats_counts['passed']}/{expected_count} Bats tests passed, "
        f"validate_one_exercise rc={val_res.returncode}"
    )
    return {
        "temp_toml_counts": temp_toml_counts,
        "per_case": per_case,
        "bats_counts": {k: v for k, v in bats_counts.items() if k != "ok_lines"},
        "validate_one_exercise": {
            "command": " ".join(val_cmd),
            "returncode": val_res.returncode,
            "ran": val_counts["ran"],
            "passed": val_counts["passed"],
            "failed": val_counts["failed"],
            "skipped": val_counts["skipped"],
            "stdout": val_res.stdout,
            "stderr": val_res.stderr,
        },
    }


def write_evidence(work_dir: pathlib.Path, evidence: dict[str, object]) -> None:
    """Save structured JSON and plain-text summary evidence files."""
    (work_dir / "evidence.json").write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")

    git_info = evidence["git"]
    hashes = evidence["file_hashes"]
    before = evidence["tests_toml_counts"]["before"]
    after = evidence["tests_toml_counts"]["after"]
    stub = evidence["stub_check"]
    orig_val = evidence["original_run"]["validate_one_exercise"]
    mod_val = evidence["modified_run"]["validate_one_exercise"]
    orig_bats = evidence["original_run"]["bats_counts"]
    mod_bats = evidence["modified_run"]["bats_counts"]

    lines = [
        "R06-T004 Saddle Points Readability and Validation Evidence",
        "=========================================================",
        "",
        "Git Baseline:",
        f"  - branch: {git_info['branch']} (HEAD {git_info['head']})",
        f"  - merge_base: {git_info['merge_base']} (via {git_info['merge_base_ref']})",
        f"  - clean_working_tree: {git_info['clean_working_tree']}",
        f"  - original example.awk sha256:   {hashes['original_example_sha256']}",
        f"  - refactored example.awk sha256: {hashes['refactored_example_sha256']}",
        f"  - learner stub sha256:           {hashes['learner_stub_sha256']}",
        "",
        "Summary of Readability Change:",
        "  - What changed: In exercises/practice/saddle-points/.meta/example.awk, extracted row_maximum(cols),",
        "    renamed ambiguous variables (Cols -> num_cols, ColsMinimum -> col_min, RowsMaximum -> row_max, i -> col),",
        "    and added a concise comment explaining the col_min[c] <= cell[r, c] <= row_max[r] invariant.",
        "  - Why it helps: Separates per-row maximum computation from column-minimum tracking, removes mixed casing,",
        "    and makes explicit why comparing row_max[row] == col_min[col] finds saddle points without storing the grid.",
        "  - Left unchanged: Public CLI interface, output ordering, empty-matrix handling, error behavior,",
        "    learner stub saddle-points.awk, test-saddle-points.bats, and .meta/tests.toml.",
        "",
        "Tool Versions:",
    ]
    for tool, version in evidence["tool_versions"].items():
        lines.append(f"  - {tool}: {version}")

    lines.extend(
        [
            "",
            "tests.toml Counts:",
            f"  - before: included={before['included']}, excluded={before['excluded']}, total={before['total']}",
            f"  - after:  included={after['included']}, excluded={after['excluded']}, total={after['total']}",
            "",
            "Learner Stub Check:",
            f"  - matches_merge_base={stub['matches_merge_base']} ({stub['merge_base'][:7]} via {stub['base_ref']}), "
            f"bats_returncode={stub['bats_returncode']}, ran={stub['bats_ran']}, passed={stub['bats_passed']}, "
            f"failed={stub['bats_failed']}, has_unimplemented_message={stub['has_unimplemented_message']}",
            "",
            "Validation Script Results:",
            f"  - original bats suite: planned={orig_bats['planned']}, ran={orig_bats['ran']}, "
            f"passed={orig_bats['passed']}, failed={orig_bats['failed']}, skipped={orig_bats['skipped']}",
            f"  - original validate_one_exercise: command={orig_val['command']!r}, rc={orig_val['returncode']}, "
            f"passed={orig_val['passed']}/{orig_val['ran']}, failed={orig_val['failed']}",
            f"  - modified bats suite: planned={mod_bats['planned']}, ran={mod_bats['ran']}, "
            f"passed={mod_bats['passed']}, failed={mod_bats['failed']}, skipped={mod_bats['skipped']}",
            f"  - modified validate_one_exercise: command={mod_val['command']!r}, rc={mod_val['returncode']}, "
            f"passed={mod_val['passed']}/{mod_val['ran']}, failed={mod_val['failed']}",
            "",
            "Before-and-After Behavioral Comparison (all enabled cases):",
        ]
    )
    for row in evidence["before_after_comparison"]:
        compact_in = row["input"].strip().replace("\n", " | ") or "<empty>"
        compact_exp = row["expected"].replace("\n", " | ") or "<empty>"
        lines.append(
            f"  - {row['name']}: input=[{compact_in}] expected=[{compact_exp}] "
            f"orig=[{row['original_actual'].replace(chr(10), ' | ') or '<empty>'}] "
            f"mod=[{row['modified_actual'].replace(chr(10), ' | ') or '<empty>'}] "
            f"match={row['outputs_match']}"
        )

    lines.extend(
        [
            "",
            "Environment / Limitations:",
            "  - bin/validate_one_exercise uses Bash 4+ 'readarray'; check.py prepends Homebrew bin paths",
            "    (/opt/homebrew/bin, /usr/local/bin) on PATH so GNU bash 5.x runs instead of macOS /bin/bash 3.2.",
        ]
    )
    (work_dir / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    work_dir = pathlib.Path(__file__).resolve().parent
    repo_root = work_dir.parents[1]
    exercise_dir = repo_root / EXERCISE_REL
    solution_rel, test_rel, example_rel = load_paths(exercise_dir)
    env = preferred_env()

    tests_toml_path = exercise_dir / ".meta" / "tests.toml"
    before_counts = count_tests_toml(tests_toml_path)
    cases = parse_bats_cases(exercise_dir / test_rel)
    if len(cases) != before_counts["included"]:
        raise RuntimeError(
            f"Parsed {len(cases)} Bats cases, expected {before_counts['included']} from tests.toml"
        )

    git_info = resolve_git_baseline(repo_root, env)
    merge_base_sha = str(git_info["merge_base"])
    merge_base_ref = str(git_info["merge_base_ref"])

    original_solution_path = exercise_dir / solution_rel
    original_solution_bytes = original_solution_path.read_bytes()

    repo_example_rel = (EXERCISE_REL / example_rel).as_posix()
    base_example_res = subprocess.run(
        ["git", "show", f"{merge_base_sha}:{repo_example_rel}"],
        cwd=repo_root,
        capture_output=True,
    )
    if base_example_res.returncode != 0:
        raise RuntimeError(
            f"Failed to read {merge_base_sha}:{repo_example_rel}: {base_example_res.stderr.decode()}"
        )

    orig_example_bytes = base_example_res.stdout
    mod_example_bytes = (exercise_dir / example_rel).read_bytes()
    if orig_example_bytes == mod_example_bytes:
        raise RuntimeError(
            f"Refactored example.awk is byte-identical to merge-base {merge_base_sha[:7]} ({merge_base_ref}); "
            "expected readability refactor"
        )

    tool_versions = get_tool_versions(env)
    stub_check = verify_unsolved_stub(
        repo_root,
        exercise_dir,
        solution_rel,
        test_rel,
        len(cases),
        merge_base_ref,
        merge_base_sha,
        env,
    )

    orig_run = run_reference_suite(
        "original", orig_example_bytes, repo_root, exercise_dir, solution_rel, test_rel, cases, env
    )
    mod_run = run_reference_suite(
        "modified", mod_example_bytes, repo_root, exercise_dir, solution_rel, test_rel, cases, env
    )

    comparison: list[dict[str, object]] = []
    for orig_case, mod_case in zip(orig_run["per_case"], mod_run["per_case"]):
        if orig_case["name"] != mod_case["name"]:
            raise RuntimeError("Case ordering mismatch between original and modified runs")
        outputs_match = (
            orig_case["actual"] == orig_case["expected"]
            and mod_case["actual"] == mod_case["expected"]
            and orig_case["actual"] == mod_case["actual"]
        )
        if not outputs_match:
            raise RuntimeError(
                f"Before/after mismatch on {orig_case['name']}: "
                f"orig={orig_case['actual']!r}, mod={mod_case['actual']!r}, expected={orig_case['expected']!r}"
            )
        comparison.append(
            {
                "name": orig_case["name"],
                "input": orig_case["input"],
                "expected": orig_case["expected"],
                "original_actual": orig_case["actual"],
                "modified_actual": mod_case["actual"],
                "original_returncode": orig_case["returncode"],
                "modified_returncode": mod_case["returncode"],
                "outputs_match": outputs_match,
            }
        )

    after_counts = count_tests_toml(tests_toml_path)
    if (
        after_counts != before_counts
        or orig_run["temp_toml_counts"] != before_counts
        or mod_run["temp_toml_counts"] != before_counts
    ):
        raise RuntimeError("tests.toml counts changed unexpectedly")
    if original_solution_path.read_bytes() != original_solution_bytes:
        raise RuntimeError("Learner solution file was modified unexpectedly")

    evidence = {
        "git": git_info,
        "file_hashes": {
            "original_example_sha256": sha256_bytes(orig_example_bytes),
            "refactored_example_sha256": sha256_bytes(mod_example_bytes),
            "learner_stub_sha256": sha256_bytes(original_solution_bytes),
        },
        "tool_versions": tool_versions,
        "tests_toml_counts": {"before": before_counts, "after": after_counts},
        "stub_check": stub_check,
        "original_run": {
            "bats_counts": orig_run["bats_counts"],
            "validate_one_exercise": orig_run["validate_one_exercise"],
        },
        "modified_run": {
            "bats_counts": mod_run["bats_counts"],
            "validate_one_exercise": mod_run["validate_one_exercise"],
        },
        "before_after_comparison": comparison,
        "learner_solution_unchanged": original_solution_path.read_bytes() == original_solution_bytes,
    }
    write_evidence(work_dir, evidence)
    print(f"[PASS] before/after comparison: all {len(comparison)} enabled cases match identically")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RuntimeError as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        sys.exit(1)
