#!/usr/bin/env python3
"""Validate rectangles .meta/config.json file mapping and runner execution."""

import json
import os
import pathlib
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib

EXERCISE_REL = pathlib.Path("exercises/practice/rectangles")

NAMED_CASES = [
    ("485b7bab-4150-40aa-a8db-73013427d08c", "no rows"),
    ("076929ed-27e8-45dc-b14b-08279944dc49", "no columns"),
    ("0a8abbd1-a0a4-4180-aa4e-65c1b1a073fa", "no rectangles"),
]


class MetadataValidationError(RuntimeError):
    """Raised when exercise metadata paths fail containment or existence checks."""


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


def validate_declared_path(exercise_dir: pathlib.Path, key: str, raw_path: str) -> pathlib.Path:
    """Resolve raw_path inside exercise_dir, rejecting traversal, escapes, and missing files."""
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise MetadataValidationError(f"files.{key}: empty or non-string path {raw_path!r}")

    pure = pathlib.PurePosixPath(raw_path)
    if pure.is_absolute():
        raise MetadataValidationError(f"files.{key}: absolute path not allowed: {raw_path!r}")
    if ".." in pure.parts:
        raise MetadataValidationError(f"files.{key}: parent traversal '..' rejected: {raw_path!r}")

    root_resolved = exercise_dir.resolve(strict=True)
    candidate = (root_resolved / pure).resolve(strict=False)
    if not candidate.is_relative_to(root_resolved):
        raise MetadataValidationError(
            f"files.{key}: resolved path {candidate} escapes exercise root {root_resolved}"
        )
    if not candidate.exists() or not candidate.is_file():
        raise MetadataValidationError(
            f"files.{key}: declared file does not exist: {raw_path!r} (resolved {candidate})"
        )
    return candidate


def resolve_config_files(exercise_dir: pathlib.Path) -> dict[str, list[dict[str, str]]]:
    """Parse .meta/config.json 'files' object and validate every declared path."""
    config_path = exercise_dir / ".meta" / "config.json"
    if not config_path.is_file():
        raise MetadataValidationError(f"Missing config.json at {config_path}")

    config = json.loads(config_path.read_text(encoding="utf-8"))
    files_obj = config.get("files")
    if not isinstance(files_obj, dict):
        raise MetadataValidationError("config.json missing 'files' object")

    for required_key in ("solution", "test"):
        entries = files_obj.get(required_key)
        if not isinstance(entries, list) or not entries:
            raise MetadataValidationError(f"config.json missing non-empty files.{required_key} list")
    if not (files_obj.get("example") or files_obj.get("exemplar")):
        raise MetadataValidationError("config.json missing non-empty files.example or files.exemplar list")

    resolved: dict[str, list[dict[str, str]]] = {}
    root_resolved = exercise_dir.resolve(strict=True)
    for key, entries in files_obj.items():
        if not isinstance(entries, list):
            raise MetadataValidationError(f"files.{key}: expected list, got {type(entries).__name__}")
        key_results: list[dict[str, str]] = []
        for raw in entries:
            target = validate_declared_path(exercise_dir, key, raw)
            key_results.append(
                {
                    "declared": raw,
                    "relative": target.relative_to(root_resolved).as_posix(),
                    "exists": True,
                    "inside_exercise": True,
                }
            )
        resolved[key] = key_results
    return resolved


def run_negative_fixtures(exercise_dir: pathlib.Path) -> list[dict[str, object]]:
    """Test three temporary invalid metadata fixtures and verify each fails for its intended reason."""
    base_config = json.loads((exercise_dir / ".meta" / "config.json").read_text(encoding="utf-8"))
    fixtures = [
        {
            "name": "missing_reference_file",
            "key": "example",
            "value": [".meta/missing-example.awk"],
            "expected_substring": "does not exist",
        },
        {
            "name": "missing_test_file",
            "key": "test",
            "value": ["missing-test-rectangles.bats"],
            "expected_substring": "does not exist",
        },
        {
            "name": "outside_exercise_path",
            "key": "solution",
            "value": ["../outside-solution.awk"],
            "expected_substring": "parent traversal",
        },
    ]

    results: list[dict[str, object]] = []
    for fx in fixtures:
        with tempfile.TemporaryDirectory(prefix=f"r06_t008_neg_{fx['name']}_") as tmpdir:
            temp_ex = pathlib.Path(tmpdir) / exercise_dir.name
            shutil.copytree(exercise_dir, temp_ex)

            bad_config = json.loads(json.dumps(base_config))
            bad_config["files"][fx["key"]] = fx["value"]
            (temp_ex / ".meta" / "config.json").write_text(
                json.dumps(bad_config, indent=2) + "\n", encoding="utf-8"
            )

            try:
                resolve_config_files(temp_ex)
            except MetadataValidationError as exc:
                err_msg = str(exc)
                if fx["expected_substring"] not in err_msg:
                    raise RuntimeError(
                        f"Negative fixture {fx['name']} failed with unexpected reason: {err_msg}"
                    ) from exc
                results.append(
                    {
                        "fixture": fx["name"],
                        "invalid_key": f"files.{fx['key']}",
                        "invalid_value": fx["value"],
                        "rejected": True,
                        "error_message": err_msg,
                    }
                )
            else:
                raise RuntimeError(f"Negative fixture {fx['name']} unexpectedly passed validation")
    return results


def count_tests_toml(tests_toml_path: pathlib.Path) -> dict[str, int]:
    """Parse tests.toml via tomllib and verify canonical counts and named UUIDs."""
    with tests_toml_path.open("rb") as fh:
        data = tomllib.load(fh)

    included = sum(1 for details in data.values() if details.get("include", True))
    excluded = len(data) - included

    for uuid, expected_desc in NAMED_CASES:
        if uuid not in data:
            raise RuntimeError(f"Missing UUID {uuid} in {tests_toml_path}")
        if not data[uuid].get("include", True):
            raise RuntimeError(f"UUID {uuid} unexpectedly excluded")
        if data[uuid].get("description") != expected_desc:
            raise RuntimeError(f"Description mismatch for {uuid}: {data[uuid].get('description')!r}")

    return {"included": included, "excluded": excluded, "total": len(data)}


def parse_bats_cases(bats_path: pathlib.Path) -> list[dict[str, str]]:
    """Extract @test names, stdin diagrams, and expected counts from test-rectangles.bats."""
    content = bats_path.read_text(encoding="utf-8")
    pattern = re.compile(
        r'@test\s+"([^"]+)"\s+\{.*?'
        r"run gawk -f [^\s]+ <<INPUT\n(.*?)INPUT\n\s*"
        r'assert_success\n\s*'
        r'assert_output "([^"]*)"',
        re.DOTALL,
    )
    cases = []
    for match in pattern.finditer(content):
        name, inp, expected = match.groups()
        cases.append({"name": name, "input": inp, "expected": expected})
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


def parse_bats_tap(stdout: str) -> dict[str, object]:
    """Parse Bats TAP output into plan, ran, passed, failed, skipped counts."""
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
    return {
        "planned": plan_count,
        "ran": len(ok_lines) + len(not_ok_lines),
        "passed": len(ok_lines),
        "failed": len(not_ok_lines),
        "skipped": len(skipped_lines),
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


def verify_unsolved_stub(
    repo_root: pathlib.Path,
    exercise_dir: pathlib.Path,
    solution_rel: pathlib.Path,
    test_rel: pathlib.Path,
    expected_count: int,
    env: dict[str, str],
) -> dict[str, object]:
    """Verify learner stub matches git HEAD and fails all Bats tests."""
    repo_solution_rel = (EXERCISE_REL / solution_rel).as_posix()
    head_res = subprocess.run(
        ["git", "show", f"HEAD:{repo_solution_rel}"],
        cwd=repo_root,
        capture_output=True,
    )
    if head_res.returncode != 0:
        raise RuntimeError(f"Failed to read HEAD:{repo_solution_rel}: {head_res.stderr.decode()}")

    matches_head = (exercise_dir / solution_rel).read_bytes() == head_res.stdout
    if not matches_head:
        raise RuntimeError(f"Learner stub {repo_solution_rel} differs from git HEAD")

    with tempfile.TemporaryDirectory(prefix="r06_t008_stub_") as tmpdir:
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

    counts = parse_bats_tap(res.stdout)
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

    return {
        "matches_git_head": matches_head,
        "bats_returncode": res.returncode,
        "bats_planned": counts["planned"],
        "bats_ran": counts["ran"],
        "bats_passed": counts["passed"],
        "bats_failed": counts["failed"],
        "has_unimplemented_message": has_msg,
    }


def run_all_checks(repo_root: pathlib.Path | None = None) -> dict[str, object]:
    """Run metadata path checks, negative fixtures, stub verification, and exercise validation."""
    if repo_root is None:
        repo_root = pathlib.Path(__file__).resolve().parents[2]
    exercise_dir = repo_root / EXERCISE_REL
    env = preferred_env()

    resolved_files = resolve_config_files(exercise_dir)
    solution_rel = pathlib.Path(resolved_files["solution"][0]["relative"])
    test_rel = pathlib.Path(resolved_files["test"][0]["relative"])
    example_key = "example" if "example" in resolved_files else "exemplar"
    example_rel = pathlib.Path(resolved_files[example_key][0]["relative"])

    negative_results = run_negative_fixtures(exercise_dir)

    tests_toml_path = exercise_dir / ".meta" / "tests.toml"
    before_counts = count_tests_toml(tests_toml_path)
    cases = parse_bats_cases(exercise_dir / test_rel)
    if len(cases) != before_counts["included"]:
        raise RuntimeError(
            f"Parsed {len(cases)} Bats cases, expected {before_counts['included']} from tests.toml"
        )

    original_solution_path = exercise_dir / solution_rel
    original_solution_bytes = original_solution_path.read_bytes()
    original_example_bytes = (exercise_dir / example_rel).read_bytes()

    branch_res = run_checked(["git", "branch", "--show-current"], cwd=repo_root, env=env)
    head_sha_res = run_checked(["git", "rev-parse", "--short", "HEAD"], cwd=repo_root, env=env)

    tool_versions = get_tool_versions(env)
    stub_check = verify_unsolved_stub(repo_root, exercise_dir, solution_rel, test_rel, len(cases), env)

    named_names = {desc for _, desc in NAMED_CASES}
    named_case_results: list[dict[str, object]] = []

    with tempfile.TemporaryDirectory(prefix="r06_t008_ref_") as tmpdir:
        temp_root = pathlib.Path(tmpdir)
        temp_exercise = temp_root / EXERCISE_REL
        shutil.copytree(exercise_dir, temp_exercise)
        shutil.copytree(repo_root / "bin", temp_root / "bin")

        for dotdir in (".meta", ".docs"):
            if not (temp_exercise / dotdir).is_dir():
                raise RuntimeError(f"Missing copied hidden directory: {dotdir}")

        shutil.copy2(temp_exercise / example_rel, temp_exercise / solution_rel)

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
                    f"Case {case['name']!r} output {actual!r} != expected {case['expected']!r}"
                )
            if case["name"] in named_names:
                named_case_results.append(
                    {
                        "name": case["name"],
                        "input": case["input"],
                        "expected": case["expected"],
                        "actual": actual,
                        "returncode": res.returncode,
                        "matches": True,
                    }
                )

        if len(named_case_results) != len(NAMED_CASES):
            raise RuntimeError(f"Expected {len(NAMED_CASES)} named cases, got {len(named_case_results)}")

        bats_env = env.copy()
        bats_env["BATS_RUN_SKIPPED"] = "true"
        bats_res = run_checked(["bats", str(test_rel)], cwd=temp_exercise, env=bats_env)
        bats_counts = parse_bats_tap(bats_res.stdout)
        if (
            bats_counts["ran"] == 0
            or bats_counts["planned"] != len(cases)
            or bats_counts["passed"] != len(cases)
            or bats_counts["failed"] != 0
            or bats_counts["skipped"] != 0
        ):
            raise RuntimeError(f"Unexpected Bats counts: {bats_counts}")

        for _, desc in NAMED_CASES:
            if not any(desc in line for line in bats_counts["ok_lines"]):
                raise RuntimeError(f"Named test {desc!r} missing from passing Bats output")

        val_cmd = ["bin/validate_one_exercise", str(EXERCISE_REL)]
        val_res = run_checked(val_cmd, cwd=temp_root, env=env)
        val_counts = parse_bats_tap(val_res.stdout)
        if (
            val_counts["ran"] == 0
            or val_counts["passed"] != len(cases)
            or val_counts["failed"] != 0
            or val_counts["skipped"] != 0
        ):
            raise RuntimeError(f"Unexpected validate_one_exercise Bats counts: {val_counts}")

        temp_after_counts = count_tests_toml(temp_exercise / ".meta" / "tests.toml")

    repo_after_counts = count_tests_toml(tests_toml_path)
    if repo_after_counts != before_counts or temp_after_counts != before_counts:
        raise RuntimeError("tests.toml counts changed unexpectedly")
    if original_solution_path.read_bytes() != original_solution_bytes:
        raise RuntimeError("Learner solution file was modified unexpectedly")
    if (exercise_dir / example_rel).read_bytes() != original_example_bytes:
        raise RuntimeError("Reference implementation file was modified unexpectedly")

    return {
        "repository": {
            "branch": branch_res.stdout.strip(),
            "head_commit": head_sha_res.stdout.strip(),
            "exercise": str(EXERCISE_REL),
        },
        "environment": {
            "platform": platform.platform(),
            "machine": platform.machine(),
            "cpu_count": os.cpu_count(),
        },
        "tool_versions": tool_versions,
        "metadata_paths": resolved_files,
        "negative_fixtures": negative_results,
        "tests_toml_counts": {"before": before_counts, "after": repo_after_counts},
        "stub_check": stub_check,
        "named_case_results": named_case_results,
        "reference_bats_counts": {k: v for k, v in bats_counts.items() if k != "ok_lines"},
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
        "learner_solution_unchanged": True,
        "reference_solution_unchanged": True,
        "overall_status": "PASS",
    }


def main() -> int:
    evidence = run_all_checks()
    print(f"[PASS] real metadata validated: {list(evidence['metadata_paths'].keys())}")
    for fx in evidence["negative_fixtures"]:
        print(f"[PASS] negative fixture {fx['fixture']}: rejected ({fx['error_message']})")
    stub = evidence["stub_check"]
    print(f"[PASS] learner stub check: matches git HEAD and fails {stub['bats_failed']}/{stub['bats_ran']} Bats tests")
    bats = evidence["reference_bats_counts"]
    val = evidence["validate_one_exercise"]
    print(f"[PASS] reference Bats suite: {bats['passed']}/{bats['ran']} passed")
    print(f"[PASS] bin/validate_one_exercise: rc={val['returncode']}, {val['passed']}/{val['ran']} passed")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RuntimeError as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        sys.exit(1)
