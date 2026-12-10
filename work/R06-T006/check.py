#!/usr/bin/env python3
"""Compare original and alternative atbash-cipher implementations across all tests."""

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

EXERCISE_REL = pathlib.Path("exercises/practice/atbash-cipher")

NAMED_CASES = [
    ("2f47ebe1-eab9-4d6b-b3c6-627562a31c77", "encode yes"),
    ("b4ffe781-ea81-4b74-b268-cc58ba21c739", "encode no"),
    ("10e48927-24ab-4c4d-9d3f-3067724ace00", "encode OMG"),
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

    for uuid, expected_desc in NAMED_CASES:
        if uuid not in data:
            raise RuntimeError(f"Missing UUID {uuid} in {tests_toml_path}")
        if not data[uuid].get("include", True):
            raise RuntimeError(f"UUID {uuid} unexpectedly excluded")
        if data[uuid].get("description") != expected_desc:
            raise RuntimeError(
                f"Description mismatch for {uuid}: {data[uuid].get('description')!r} != {expected_desc!r}"
            )

    return {"included": included, "excluded": excluded, "total": len(data)}


def parse_bats_cases(bats_path: pathlib.Path) -> list[dict[str, str]]:
    """Extract @test names, directions, inputs, and expected outputs from test-atbash-cipher.bats."""
    content = bats_path.read_text(encoding="utf-8")
    pattern = re.compile(
        r'@test\s+"([^"]+)"\s+\{.*?'
        r'run gawk -f [^\s]+ -v direction=(encode|decode) <<< "([^"]*)"\n\s*'
        r'assert_success\n\s*'
        r'assert_output "([^"]*)"',
        re.DOTALL,
    )
    cases = []
    for match in pattern.finditer(content):
        name, direction, inp, expected = match.groups()
        cases.append(
            {
                "name": name,
                "direction": direction,
                "input": inp,
                "expected": expected,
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

    with tempfile.TemporaryDirectory(prefix="r06_t006_stub_") as tmpdir:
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

    print(
        f"[PASS] learner stub check: matches git HEAD and fails {counts['failed']}/{expected_count} "
        f"Bats tests (rc={res.returncode})"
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


def verify_genuinely_different(orig_text: str, alt_text: str) -> None:
    """Confirm the two implementations use distinct representations and control flow."""
    orig_checks = ("translation[" in orig_text, "FPAT" in orig_text, "substr($0, i, 5)" in orig_text)
    alt_checks = ('@load "ordchr"' in alt_text, "ord(" in alt_text, "chr(" in alt_text, "gsub(" in alt_text, "translation" not in alt_text, "FPAT" not in alt_text)
    if not (all(orig_checks) and all(alt_checks)):
        raise RuntimeError("Alternative implementation does not differ structurally from original reference")


def run_implementation_suite(
    label: str,
    impl_bytes: bytes,
    repo_root: pathlib.Path,
    exercise_dir: pathlib.Path,
    solution_rel: pathlib.Path,
    test_rel: pathlib.Path,
    example_rel: pathlib.Path,
    cases: list[dict[str, str]],
    env: dict[str, str],
) -> dict[str, object]:
    """Run direct gawk cases, Bats, and validate_one_exercise in a fresh temporary copy."""
    expected_count = len(cases)
    with tempfile.TemporaryDirectory(prefix=f"r06_t006_{label}_") as tmpdir:
        temp_root = pathlib.Path(tmpdir)
        temp_exercise = temp_root / EXERCISE_REL
        shutil.copytree(exercise_dir, temp_exercise)
        shutil.copytree(repo_root / "bin", temp_root / "bin")

        for dotdir in (".meta", ".docs"):
            if not (temp_exercise / dotdir).is_dir():
                raise RuntimeError(f"{label}: missing copied hidden directory {dotdir}")

        # Substitute into both solution_rel (for Bats) and example_rel (for bin/validate_one_exercise).
        (temp_exercise / solution_rel).write_bytes(impl_bytes)
        (temp_exercise / example_rel).write_bytes(impl_bytes)

        per_case: list[dict[str, object]] = []
        for case in cases:
            res = run_checked(
                ["gawk", "-f", str(solution_rel), "-v", f"direction={case['direction']}"],
                cwd=temp_exercise,
                env=env,
                stdin=case["input"] + "\n",
            )
            actual = res.stdout.rstrip("\n")
            if actual != case["expected"]:
                raise RuntimeError(
                    f"{label}: case {case['name']!r} output {actual!r} != expected {case['expected']!r}"
                )
            per_case.append(
                {
                    "name": case["name"],
                    "direction": case["direction"],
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
        bats_counts = parse_bats_tap(bats_res.stdout)
        if (
            bats_counts["ran"] == 0
            or bats_counts["planned"] != expected_count
            or bats_counts["passed"] != expected_count
            or bats_counts["failed"] != 0
            or bats_counts["skipped"] != 0
        ):
            raise RuntimeError(f"{label}: unexpected Bats counts {bats_counts}")

        for _, case_name in NAMED_CASES:
            if not any(case_name in line for line in bats_counts["ok_lines"]):
                raise RuntimeError(f"{label}: named test {case_name!r} missing from passing Bats output")

        val_cmd = ["bin/validate_one_exercise", str(EXERCISE_REL)]
        val_res = run_checked(val_cmd, cwd=temp_root, env=env)
        val_counts = parse_bats_tap(val_res.stdout)
        if (
            val_counts["ran"] == 0
            or val_counts["passed"] != expected_count
            or val_counts["failed"] != 0
            or val_counts["skipped"] != 0
        ):
            raise RuntimeError(f"{label}: unexpected validate_one_exercise counts {val_counts}")

        temp_toml_counts = count_tests_toml(temp_exercise / ".meta" / "tests.toml")

    print(
        f"[PASS] {label} approach: {bats_counts['passed']}/{expected_count} Bats tests passed, "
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

    before = evidence["tests_toml_counts"]["before"]
    after = evidence["tests_toml_counts"]["after"]
    stub = evidence["stub_check"]
    orig_val = evidence["original_run"]["validate_one_exercise"]
    alt_val = evidence["alternative_run"]["validate_one_exercise"]
    env_info = evidence["environment"]

    lines = [
        "R06-T006 Atbash Cipher Approach Comparison and Validation Evidence",
        "================================================================",
        "",
        "Environment & Tool Versions:",
        f"  - platform: {env_info['platform']} ({env_info['machine']}, cpus={env_info['cpu_count']})",
    ]
    for tool, version in evidence["tool_versions"].items():
        lines.append(f"  - {tool}: {version}")

    lines.extend(
        [
            "",
            "Approaches Compared:",
            f"  - Original (.meta/example.awk): {evidence['approaches']['original']}",
            f"  - Alternative (work/R06-T006/alternative.awk): {evidence['approaches']['alternative']}",
            "",
            "tests.toml Counts:",
            f"  - before: included={before['included']}, excluded={before['excluded']}, total={before['total']}",
            f"  - after:  included={after['included']}, excluded={after['excluded']}, total={after['total']}",
            "",
            "Learner Stub Check:",
            f"  - matches_git_head={stub['matches_git_head']}, bats_returncode={stub['bats_returncode']}, "
            f"ran={stub['bats_ran']}, passed={stub['bats_passed']}, failed={stub['bats_failed']}, "
            f"has_unimplemented_message={stub['has_unimplemented_message']}",
            "",
            "Validation Script Results:",
            f"  - original validate_one_exercise: command={orig_val['command']!r}, rc={orig_val['returncode']}, "
            f"passed={orig_val['passed']}/{orig_val['ran']}, failed={orig_val['failed']}",
            f"  - alternative validate_one_exercise: command={alt_val['command']!r}, rc={alt_val['returncode']}, "
            f"passed={alt_val['passed']}/{alt_val['ran']}, failed={alt_val['failed']}",
            "",
            "Per-Case Comparison (Original vs Alternative):",
        ]
    )
    for row in evidence["comparison"]:
        lines.append(
            f"  - {row['name']} ({row['direction']}): input={row['input']!r} "
            f"expected={row['expected']!r} orig={row['original_actual']!r} "
            f"alt={row['alternative_actual']!r} rc=({row['original_returncode']},{row['alternative_returncode']}) "
            f"match={row['outputs_match']}"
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

    original_solution_path = exercise_dir / solution_rel
    original_solution_bytes = original_solution_path.read_bytes()

    orig_bytes = (exercise_dir / example_rel).read_bytes()
    alt_path = work_dir / "alternative.awk"
    alt_bytes = alt_path.read_bytes()
    verify_genuinely_different(orig_bytes.decode("utf-8"), alt_bytes.decode("utf-8"))

    tool_versions = get_tool_versions(env)
    stub_check = verify_unsolved_stub(repo_root, exercise_dir, solution_rel, test_rel, len(cases), env)

    orig_run = run_implementation_suite(
        "original", orig_bytes, repo_root, exercise_dir, solution_rel, test_rel, example_rel, cases, env
    )
    alt_run = run_implementation_suite(
        "alternative", alt_bytes, repo_root, exercise_dir, solution_rel, test_rel, example_rel, cases, env
    )

    comparison: list[dict[str, object]] = []
    for orig_case, alt_case in zip(orig_run["per_case"], alt_run["per_case"]):
        if orig_case["name"] != alt_case["name"]:
            raise RuntimeError("Case ordering mismatch between original and alternative runs")
        outputs_match = (
            orig_case["actual"] == orig_case["expected"]
            and alt_case["actual"] == orig_case["expected"]
            and orig_case["actual"] == alt_case["actual"]
        )
        if not outputs_match:
            raise RuntimeError(
                f"Output mismatch on {orig_case['name']}: "
                f"orig={orig_case['actual']!r}, alt={alt_case['actual']!r}, expected={orig_case['expected']!r}"
            )
        comparison.append(
            {
                "name": orig_case["name"],
                "direction": orig_case["direction"],
                "input": orig_case["input"],
                "expected": orig_case["expected"],
                "original_actual": orig_case["actual"],
                "alternative_actual": alt_case["actual"],
                "original_returncode": orig_case["returncode"],
                "alternative_returncode": alt_case["returncode"],
                "outputs_match": outputs_match,
            }
        )

    after_counts = count_tests_toml(tests_toml_path)
    if (
        after_counts != before_counts
        or orig_run["temp_toml_counts"] != before_counts
        or alt_run["temp_toml_counts"] != before_counts
    ):
        raise RuntimeError("tests.toml counts changed unexpectedly")
    if original_solution_path.read_bytes() != original_solution_bytes:
        raise RuntimeError("Learner solution file was modified unexpectedly")

    evidence = {
        "environment": {
            "platform": platform.platform(),
            "machine": platform.machine(),
            "cpu_count": os.cpu_count(),
        },
        "tool_versions": tool_versions,
        "approaches": {
            "original": "36-entry associative translation table + FPAT='[[:alpha:][:digit:]]' field re-splitting + second-pass substr 5-char chunking",
            "alternative": "Zero-table ASCII codepoint reflection (ord('a')+ord('z')-ord(ch)) via @load 'ordchr' + gsub(/[^a-z0-9]/, '') + single-pass printf streaming",
        },
        "tests_toml_counts": {"before": before_counts, "after": after_counts},
        "stub_check": stub_check,
        "original_run": {
            "bats_counts": orig_run["bats_counts"],
            "validate_one_exercise": orig_run["validate_one_exercise"],
        },
        "alternative_run": {
            "bats_counts": alt_run["bats_counts"],
            "validate_one_exercise": alt_run["validate_one_exercise"],
        },
        "comparison": comparison,
        "learner_solution_unchanged": True,
    }
    write_evidence(work_dir, evidence)
    print(f"[PASS] comparison: all {len(comparison)} enabled cases match identically across both approaches")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RuntimeError as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        sys.exit(1)
