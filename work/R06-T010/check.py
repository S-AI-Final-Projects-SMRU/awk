#!/usr/bin/env python3
"""Validation and evidence script for R06-T010 (gigasecond)."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from datetime import datetime, timezone
from pathlib import Path

EXERCISE_REL = Path("exercises/practice/gigasecond")
REQUIRED_DATE_ONLY_CASES = (
    "date only specification of time",
    "second test for date only specification of time",
    "third test for date only specification of time",
)


def preferred_env() -> dict[str, str]:
    """Return environment with Homebrew paths first so Bash 4+ and tools resolve."""
    env = os.environ.copy()
    prefix = [p for p in ("/opt/homebrew/bin", "/usr/local/bin") if Path(p).is_dir()]
    existing = env.get("PATH", "")
    env["PATH"] = ":".join(prefix + ([existing] if existing else []))
    return env


def run_cmd(
    cmd: list[str], cwd: Path, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """Execute a command capturing text stdout and stderr without raising."""
    return subprocess.run(
        cmd,
        cwd=str(cwd),
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def sha256_file(path: Path) -> str:
    """Compute SHA-256 digest of a file."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def resolve_exercise_path(exercise_dir: Path, raw_path: str) -> Path:
    """Validate that a metadata path is relative, non-escaping, and exists."""
    if not raw_path:
        raise ValueError("Empty path in exercise config.json")
    rel = Path(raw_path)
    if rel.is_absolute() or ".." in rel.parts:
        raise ValueError(f"Invalid escaping or absolute path: {raw_path}")
    ex_root = exercise_dir.resolve()
    resolved = (exercise_dir / rel).resolve()
    if not resolved.is_relative_to(ex_root):
        raise ValueError(f"Symlink or path escapes exercise directory: {raw_path}")
    if not resolved.exists():
        raise FileNotFoundError(f"Declared exercise file not found: {raw_path}")
    return resolved


def load_config_paths(exercise_dir: Path) -> dict[str, Path]:
    """Resolve solution, test, and example paths from .meta/config.json."""
    config_path = exercise_dir / ".meta" / "config.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    files = config.get("files", {})
    validated: dict[str, list[Path]] = {}
    for category, entries in files.items():
        if isinstance(entries, list):
            validated[category] = [
                resolve_exercise_path(exercise_dir, item) for item in entries
            ]
    for key in ("solution", "test", "example"):
        if not validated.get(key):
            raise ValueError(f"Missing required files.{key} entry in config.json")
    return {
        "solution": validated["solution"][0],
        "test": validated["test"][0],
        "example": validated["example"][0],
    }


def load_tests_toml(toml_path: Path) -> dict[str, object]:
    """Parse .meta/tests.toml using tomllib and derive enabled/excluded counts."""
    data = tomllib.loads(toml_path.read_text(encoding="utf-8"))
    entries = []
    included = 0
    excluded = 0
    for uuid, meta in data.items():
        if not isinstance(meta, dict):
            continue
        is_included = meta.get("include", True)
        if not isinstance(is_included, bool):
            raise ValueError(f"Non-boolean include flag for {uuid}")
        if is_included:
            included += 1
        else:
            excluded += 1
        entries.append(
            {
                "uuid": uuid,
                "description": meta.get("description", ""),
                "include": is_included,
            }
        )
    included_names = {e["description"] for e in entries if e["include"]}
    for required in REQUIRED_DATE_ONLY_CASES:
        if required not in included_names:
            raise AssertionError(
                f"Required case missing or excluded in tests.toml: {required}"
            )
    return {
        "total": len(entries),
        "included": included,
        "excluded": excluded,
        "entries": entries,
    }


def parse_bats_cases(bats_path: Path) -> list[dict[str, str]]:
    """Extract enabled @test blocks, inputs, and expected outputs from Bats file."""
    text = bats_path.read_text(encoding="utf-8")
    header_re = re.compile(r"^@test\s+(['\"])(.+?)\1\s*\{", re.MULTILINE)
    matches = list(header_re.finditer(text))
    cases: list[dict[str, str]] = []
    for idx, match in enumerate(matches):
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        body = text[start:end]
        input_match = re.search(r"<<<\s*(['\"])(.*?)\1", body)
        output_match = re.search(r"assert_output\s+(['\"])(.*?)\1", body)
        if not input_match or not output_match:
            raise ValueError(
                f"Could not parse input/output in Bats test: {match.group(2)}"
            )
        cases.append(
            {
                "name": match.group(2),
                "input": input_match.group(2),
                "expected_output": output_match.group(2),
            }
        )
    return cases


def parse_tap(output: str) -> dict[str, object]:
    """Parse TAP test results from Bats or validate_one_exercise output."""
    planned = 0
    tests: list[dict[str, object]] = []
    for line in output.splitlines():
        plan_match = re.match(r"^1\.\.(\d+)\s*$", line.strip())
        if plan_match:
            planned = int(plan_match.group(1))
            continue
        case_match = re.match(r"^(ok|not ok)\s+(\d+)\s+(.*)$", line)
        if case_match:
            status_word, num_str, rest = case_match.groups()
            is_skip = "# skip" in rest.lower()
            if is_skip:
                outcome = "skipped"
            elif status_word == "ok":
                outcome = "passed"
            else:
                outcome = "failed"
            tests.append(
                {
                    "number": int(num_str),
                    "description": rest.strip(),
                    "outcome": outcome,
                }
            )
    passed = sum(1 for t in tests if t["outcome"] == "passed")
    failed = sum(1 for t in tests if t["outcome"] == "failed")
    skipped = sum(1 for t in tests if t["outcome"] == "skipped")
    return {
        "planned": planned,
        "executed": len(tests),
        "passed": passed,
        "failed": failed,
        "skipped": skipped,
        "tests": tests,
    }


def validate_tap_result(
    tap: dict[str, object], rc: int, label: str, expected_count: int | None = None
) -> None:
    """Ensure a test run exited cleanly, executed non-zero tests, and had no skips/failures."""
    if rc != 0:
        raise AssertionError(f"{label} exited with non-zero code {rc}")
    if tap["executed"] == 0 or tap["planned"] == 0:
        raise AssertionError(
            f"{label} executed zero tests (planned={tap['planned']}, executed={tap['executed']})"
        )
    if tap["failed"] != 0:
        raise AssertionError(f"{label} reported {tap['failed']} failed tests")
    if tap["skipped"] != 0:
        raise AssertionError(f"{label} reported {tap['skipped']} unexpected skips")
    if tap["planned"] != tap["executed"]:
        raise AssertionError(
            f"{label} planned {tap['planned']} tests but executed {tap['executed']}"
        )
    if expected_count is not None and tap["executed"] != expected_count:
        raise AssertionError(
            f"{label} executed {tap['executed']} tests; expected {expected_count}"
        )


def collect_versions(repo_root: Path, env: dict[str, str]) -> dict[str, str]:
    """Collect runtime tool versions and Git context."""
    def first_line(cmd: list[str]) -> str:
        res = run_cmd(cmd, repo_root, env)
        text = (res.stdout or res.stderr).strip()
        return text.splitlines()[0] if text else f"rc={res.returncode}"

    return {
        "os": f"{platform.system()} {platform.release()} ({platform.machine()})",
        "python": platform.python_version(),
        "gawk": first_line(["gawk", "--version"]),
        "bats": first_line(["bats", "--version"]),
        "jq": first_line(["jq", "--version"]),
        "bash": first_line(["bash", "--version"]),
        "git_branch": first_line(["git", "rev-parse", "--abbrev-ref", "HEAD"]),
        "git_head": first_line(["git", "rev-parse", "HEAD"]),
    }


def build_temp_repo(
    repo_root: Path,
    exercise_dir: Path,
    solution_rel: Path,
    example_path: Path | None = None,
    override_solution_text: str | None = None,
    override_bats_text: str | None = None,
    test_rel: Path | None = None,
) -> tuple[tempfile.TemporaryDirectory[str], Path, Path]:
    """Create an isolated temporary repo copy containing bin/ and the exercise."""
    tmpdir = tempfile.TemporaryDirectory(prefix="r06-t010-")
    temp_root = Path(tmpdir.name)
    shutil.copytree(repo_root / "bin", temp_root / "bin")
    temp_ex = temp_root / EXERCISE_REL
    temp_ex.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(exercise_dir, temp_ex, symlinks=True)

    target_solution = temp_ex / solution_rel
    if override_solution_text is not None:
        target_solution.write_text(override_solution_text, encoding="utf-8")
    elif example_path is not None:
        shutil.copyfile(example_path, target_solution)

    if override_bats_text is not None and test_rel is not None:
        (temp_ex / test_rel).write_text(override_bats_text, encoding="utf-8")

    return tmpdir, temp_root, temp_ex


def run_direct_cases(
    cases: list[dict[str, str]], awk_file: Path, cwd: Path, env: dict[str, str]
) -> list[dict[str, object]]:
    """Run gawk directly on each parsed test case input and check exact output."""
    results: list[dict[str, object]] = []
    for case in cases:
        proc = subprocess.run(
            ["gawk", "-f", str(awk_file)],
            input=case["input"] + "\n",
            cwd=str(cwd),
            env=env,
            text=True,
            capture_output=True,
            check=False,
        )
        actual = proc.stdout.rstrip("\r\n")
        passed = proc.returncode == 0 and actual == case["expected_output"]
        results.append(
            {
                "name": case["name"],
                "input": case["input"],
                "expected_output": case["expected_output"],
                "actual_output": actual,
                "stderr": proc.stderr.strip(),
                "returncode": proc.returncode,
                "passed": passed,
                "is_selected_date_only": case["name"] in REQUIRED_DATE_ONLY_CASES,
            }
        )
        if not passed:
            raise AssertionError(
                f"Direct gawk failed for '{case['name']}': "
                f"rc={proc.returncode}, expected={case['expected_output']!r}, actual={actual!r}"
            )
    return results


def main() -> int:
    repo_root = Path(__file__).resolve().parents[2]
    exercise_dir = repo_root / EXERCISE_REL
    env = preferred_env()
    temp_paths_created: list[str] = []

    config_paths = load_config_paths(exercise_dir)
    solution_rel = config_paths["solution"].relative_to(exercise_dir)
    test_rel = config_paths["test"].relative_to(exercise_dir)
    example_rel = config_paths["example"].relative_to(exercise_dir)

    protected_files = {
        "solution": config_paths["solution"],
        "example": config_paths["example"],
        "test": config_paths["test"],
        "tests_toml": exercise_dir / ".meta" / "tests.toml",
        "config_json": exercise_dir / ".meta" / "config.json",
    }
    hashes_before = {k: sha256_file(p) for k, p in protected_files.items()}

    # Verify learner stub matches git HEAD exactly
    head_stub = subprocess.run(
        ["git", "show", f"HEAD:{EXERCISE_REL / solution_rel}"],
        cwd=str(repo_root),
        capture_output=True,
        check=True,
    )
    if hashlib.sha256(head_stub.stdout).hexdigest() != hashes_before["solution"]:
        raise AssertionError("Learner stub differs from git HEAD before execution")

    toml_summary = load_tests_toml(protected_files["tests_toml"])
    bats_cases = parse_bats_cases(config_paths["test"])
    if len(bats_cases) != toml_summary["included"]:
        raise AssertionError(
            f"Bats case count ({len(bats_cases)}) != tests.toml included ({toml_summary['included']})"
        )

    # 1. Verify learner stub still fails tests in isolated temp copy
    tmpdir = None
    try:
        tmpdir, _, temp_ex = build_temp_repo(repo_root, exercise_dir, solution_rel)
        temp_paths_created.append(tmpdir.name)
        stub_proc = run_cmd(["bats", str(test_rel)], temp_ex, {**env, "BATS_RUN_SKIPPED": "true"})
        stub_tap = parse_tap(stub_proc.stdout)
        if stub_proc.returncode == 0 or stub_tap["failed"] == 0:
            raise AssertionError("Expected learner stub to fail tests, but it passed")
        stub_result = {
            "matches_git_head": True,
            "returncode": stub_proc.returncode,
            "tap": {k: v for k, v in stub_tap.items() if k != "tests"},
        }
    finally:
        if tmpdir is not None:
            tmpdir.cleanup()

    # 2. Validate maintained reference in isolated temp copy (direct gawk, Bats, validate_one_exercise)
    tmpdir = None
    try:
        tmpdir, temp_root, temp_ex = build_temp_repo(
            repo_root,
            exercise_dir,
            solution_rel,
            example_path=config_paths["example"],
        )
        temp_paths_created.append(tmpdir.name)

        direct_results = run_direct_cases(
            bats_cases, temp_ex / solution_rel, temp_ex, env
        )

        bats_proc = run_cmd(
            ["bats", str(test_rel)], temp_ex, {**env, "BATS_RUN_SKIPPED": "true"}
        )
        bats_tap = parse_tap(bats_proc.stdout)
        validate_tap_result(
            bats_tap,
            bats_proc.returncode,
            "Temp Bats run",
            expected_count=toml_summary["included"],
        )

        val_proc = run_cmd(
            ["bin/validate_one_exercise", str(EXERCISE_REL)], temp_root, env
        )
        val_tap = parse_tap(val_proc.stdout)
        validate_tap_result(
            val_tap,
            val_proc.returncode,
            "bin/validate_one_exercise",
            expected_count=toml_summary["included"],
        )
    finally:
        if tmpdir is not None:
            tmpdir.cleanup()

    # 3. Negative checks: verify failures and zero-test selections are caught
    tmpdir = None
    try:
        tmpdir, _, temp_ex = build_temp_repo(
            repo_root,
            exercise_dir,
            solution_rel,
            override_solution_text='BEGIN { print "wrong" }\n',
        )
        temp_paths_created.append(tmpdir.name)
        bad_proc = run_cmd(
            ["bats", str(test_rel)], temp_ex, {**env, "BATS_RUN_SKIPPED": "true"}
        )
        bad_tap = parse_tap(bad_proc.stdout)
        try:
            validate_tap_result(bad_tap, bad_proc.returncode, "Broken reference fixture")
        except AssertionError as exc:
            broken_check = {
                "detected_failure": True,
                "returncode": bad_proc.returncode,
                "failed": bad_tap["failed"],
                "message": str(exc),
            }
        else:
            raise AssertionError("Negative broken-reference check unexpectedly passed")
    finally:
        if tmpdir is not None:
            tmpdir.cleanup()

    tmpdir = None
    try:
        empty_bats = "load ./bats-extra\n# no enabled tests\n"
        tmpdir, _, temp_ex = build_temp_repo(
            repo_root,
            exercise_dir,
            solution_rel,
            example_path=config_paths["example"],
            override_bats_text=empty_bats,
            test_rel=test_rel,
        )
        temp_paths_created.append(tmpdir.name)
        empty_proc = run_cmd(
            ["bats", str(test_rel)], temp_ex, {**env, "BATS_RUN_SKIPPED": "true"}
        )
        empty_tap = parse_tap(empty_proc.stdout)
        try:
            validate_tap_result(empty_tap, empty_proc.returncode, "Empty test fixture")
        except AssertionError as exc:
            empty_check = {
                "detected_zero_tests": True,
                "returncode": empty_proc.returncode,
                "executed": empty_tap["executed"],
                "message": str(exc),
            }
        else:
            raise AssertionError("Negative zero-test check unexpectedly passed")
    finally:
        if tmpdir is not None:
            tmpdir.cleanup()

    hashes_after = {k: sha256_file(p) for k, p in protected_files.items()}
    if hashes_before != hashes_after:
        raise AssertionError("Protected repository file hash changed during validation")

    temp_cleaned_up = all(not Path(p).exists() for p in temp_paths_created)
    if not temp_cleaned_up:
        raise AssertionError("One or more temporary directories were not cleaned up")

    versions = collect_versions(repo_root, env)
    evidence = {
        "task": "R06-T010",
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "versions": versions,
        "resolved_paths": {
            "solution": str(solution_rel),
            "test": str(test_rel),
            "example": str(example_rel),
        },
        "tests_toml": {
            "total": toml_summary["total"],
            "included": toml_summary["included"],
            "excluded": toml_summary["excluded"],
        },
        "direct_cases": direct_results,
        "bats_run": {
            "returncode": bats_proc.returncode,
            "tap": bats_tap,
            "stdout": bats_proc.stdout,
            "stderr": bats_proc.stderr,
        },
        "validate_one_exercise": {
            "command": f"bin/validate_one_exercise {EXERCISE_REL}",
            "returncode": val_proc.returncode,
            "tap": val_tap,
            "stdout": val_proc.stdout,
            "stderr": val_proc.stderr,
        },
        "learner_stub_check": stub_result,
        "negative_checks": {
            "broken_reference": broken_check,
            "empty_test_selection": empty_check,
        },
        "integrity": {
            "hashes_before": hashes_before,
            "hashes_after": hashes_after,
            "all_unchanged": True,
        },
        "temp_cleanup": {
            "directories_checked": temp_paths_created,
            "all_cleaned_up": temp_cleaned_up,
        },
    }

    work_dir = Path(__file__).resolve().parent
    (work_dir / "evidence.json").write_text(
        json.dumps(evidence, indent=2) + "\n", encoding="utf-8"
    )

    summary_lines = [
        "R06-T010 Validation Summary (gigasecond)",
        f"Branch: {versions['git_branch']} (HEAD {versions['git_head'][:7]})",
        f"Python: {versions['python']} | {versions['gawk']}",
        f"Bats: {versions['bats']} | jq: {versions['jq']}",
        f"Bash: {versions['bash']}",
        (
            f"tests.toml: {toml_summary['total']} total, "
            f"{toml_summary['included']} included, {toml_summary['excluded']} excluded"
        ),
        (
            f"Temp Bats run: rc={bats_proc.returncode}, "
            f"passed={bats_tap['passed']}/{bats_tap['executed']}, "
            f"failed={bats_tap['failed']}, skipped={bats_tap['skipped']}"
        ),
        (
            f"bin/validate_one_exercise: rc={val_proc.returncode}, "
            f"passed={val_tap['passed']}/{val_tap['executed']}, "
            f"failed={val_tap['failed']}, skipped={val_tap['skipped']}"
        ),
        "Selected date-only contract cases:",
    ]
    for item in direct_results:
        if item["is_selected_date_only"]:
            summary_lines.append(
                f"  - {item['name']}: input={item['input']!r} -> "
                f"actual={item['actual_output']!r} (expected={item['expected_output']!r}, rc={item['returncode']})"
            )
    summary_lines.extend(
        [
            f"Learner stub check: matches git HEAD, failed as expected (rc={stub_result['returncode']}, failed={stub_result['tap']['failed']})",
            f"Negative checks: broken reference detected (rc={broken_check['returncode']}), empty selection detected (executed={empty_check['executed']})",
            "Protected file SHA-256 integrity: unchanged before and after execution",
            f"Temporary directories cleaned up: {temp_cleaned_up} ({len(temp_paths_created)} directories)",
        ]
    )
    (work_dir / "summary.txt").write_text(
        "\n".join(summary_lines) + "\n", encoding="utf-8"
    )
    print("\n".join(summary_lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
