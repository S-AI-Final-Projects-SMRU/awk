#!/usr/bin/env python3
"""Validate darts reference tests, learner stub, and AWK micro-examples."""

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

EXERCISE_REL = pathlib.Path("exercises/practice/darts")

NAMED_CASES = [
    ("9033f731-0a3a-4d9c-b1c0-34a1c8362afb", "Missed target"),
    ("4c9f6ff4-c489-45fd-be8a-1fcb08b4d0ba", "On the outer circle"),
    ("14378687-ee58-4c9b-a323-b089d5274be8", "On the middle circle"),
]

MICRO_INPUT = "  3  -4 \n"
MICRO_EXAMPLES = [
    {
        "name": "micro_example",
        "file": "micro_example.awk",
        "expected": "NF=2 x=[3] y=[-4] sum=-1",
    },
    {
        "name": "pitfall_example",
        "file": "pitfall_example.awk",
        "expected": "NF=6 x=[] y=[] sum=0",
    },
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
    """Extract @test names, inputs, and expected outputs from test-darts.bats."""
    content = bats_path.read_text(encoding="utf-8")
    pattern = re.compile(
        r'@test\s+"([^"]+)"\s+\{.*?'
        r"run gawk -f [^\s]+ <<< '([^']*)'\n\s*"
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

    with tempfile.TemporaryDirectory(prefix="r06_t007_stub_") as tmpdir:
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


def verify_micro_examples(
    work_dir: pathlib.Path,
    hints_path: pathlib.Path,
    env: dict[str, str],
) -> list[dict[str, object]]:
    """Run both standalone micro-examples and confirm they agree with hints.md."""
    hints_text = hints_path.read_text(encoding="utf-8")
    if "sqrt(" in hints_text:
        raise RuntimeError("hints.md appears to expose the full darts formula")

    results: list[dict[str, object]] = []
    for spec in MICRO_EXAMPLES:
        script_path = work_dir / spec["file"]
        script_text = script_path.read_text(encoding="utf-8").strip()
        if script_text not in hints_text or spec["expected"] not in hints_text:
            raise RuntimeError(f"hints.md missing {spec['name']} snippet or expected output")

        res = run_checked(
            ["gawk", "-f", str(script_path)],
            cwd=work_dir,
            env=env,
            stdin=MICRO_INPUT,
        )
        actual = res.stdout.rstrip("\n")
        if actual != spec["expected"]:
            raise RuntimeError(
                f"{spec['name']} produced {actual!r}, expected {spec['expected']!r}"
            )
        results.append(
            {
                "name": spec["name"],
                "file": str(script_path.relative_to(work_dir.parents[1])),
                "input": MICRO_INPUT.rstrip("\n"),
                "expected": spec["expected"],
                "actual": actual,
                "returncode": res.returncode,
                "passed": True,
                "documented_in_hints": True,
            }
        )
        print(f"[PASS] {spec['name']}: output {actual!r} matches documented expectation")

    if results[0]["actual"] == results[1]["actual"]:
        raise RuntimeError("Micro-example and pitfall example did not produce contrasting outputs")
    return results


def write_evidence(work_dir: pathlib.Path, evidence: dict[str, object]) -> None:
    """Save structured JSON and plain-text summary evidence files."""
    (work_dir / "evidence.json").write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")

    env_info = evidence["environment"]
    before = evidence["tests_toml_counts"]["before"]
    after = evidence["tests_toml_counts"]["after"]
    stub = evidence["stub_check"]
    bats = evidence["reference_bats_counts"]
    val = evidence["validate_one_exercise"]

    lines = [
        "R06-T007 Darts AWK-Specific Guidance and Validation Evidence",
        "==========================================================",
        "",
        "Environment & Tool Versions:",
        f"  - platform: {env_info['platform']} ({env_info['machine']}, cpus={env_info['cpu_count']})",
    ]
    for tool, version in evidence["tool_versions"].items():
        lines.append(f"  - {tool}: {version}")

    lines.extend(
        [
            "",
            "Selected AWK Construct:",
            "  - Record and field splitting (default FS = ' ', patternless per-record action, $1/$2).",
            "  - Contrasted against regex FS = '[ ]', which disables whitespace-trimming/collapsing and yields empty fields.",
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
            "Reference Validation (in temporary copy):",
            f"  - bats: planned={bats['planned']}, ran={bats['ran']}, passed={bats['passed']}, "
            f"failed={bats['failed']}, skipped={bats['skipped']}",
            f"  - validate_one_exercise: command={val['command']!r}, rc={val['returncode']}, "
            f"passed={val['passed']}/{val['ran']}, failed={val['failed']}",
            "",
            "Named Canonical Cases:",
        ]
    )
    for row in evidence["named_case_results"]:
        lines.append(
            f"  - {row['name']}: input={row['input']!r} expected={row['expected']!r} "
            f"actual={row['actual']!r} rc={row['returncode']} passed={row['passed']}"
        )

    lines.append("")
    lines.append("Standalone Micro-Examples:")
    for ex in evidence["micro_examples"]:
        lines.append(
            f"  - {ex['name']} ({ex['file']}): input={ex['input']!r} expected={ex['expected']!r} "
            f"actual={ex['actual']!r} rc={ex['returncode']} passed={ex['passed']}"
        )

    lines.extend(
        [
            "",
            "Summary:",
            f"  - All {bats['passed']}/{bats['ran']} enabled darts tests and bin/validate_one_exercise "
            f"({val['passed']}/{val['ran']}) pass against .meta/example.awk.",
            "  - Both standalone micro-examples match the outputs documented in exercises/practice/darts/.docs/hints.md.",
            "  - Learner stub darts.awk and maintained reference .meta/example.awk remain unmodified.",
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

    original_solution_path = exercise_dir / solution_rel
    original_solution_bytes = original_solution_path.read_bytes()
    original_example_bytes = (exercise_dir / example_rel).read_bytes()

    tool_versions = get_tool_versions(env)
    stub_check = verify_unsolved_stub(repo_root, exercise_dir, solution_rel, test_rel, len(cases), env)
    micro_results = verify_micro_examples(work_dir, exercise_dir / ".docs" / "hints.md", env)

    named_names = {desc for _, desc in NAMED_CASES}
    named_case_results: list[dict[str, object]] = []

    with tempfile.TemporaryDirectory(prefix="r06_t007_ref_") as tmpdir:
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
                stdin=case["input"] + "\n",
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
                        "passed": True,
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
        print(f"[PASS] reference Bats suite: {bats_counts['passed']}/{len(cases)} passed, 0 failed, 0 skipped")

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
        print(
            f"[PASS] bin/validate_one_exercise succeeded (rc={val_res.returncode}, "
            f"{val_counts['passed']}/{len(cases)} passed)"
        )

        temp_after_counts = count_tests_toml(temp_exercise / ".meta" / "tests.toml")

    repo_after_counts = count_tests_toml(tests_toml_path)
    if repo_after_counts != before_counts or temp_after_counts != before_counts:
        raise RuntimeError("tests.toml counts changed unexpectedly")
    if original_solution_path.read_bytes() != original_solution_bytes:
        raise RuntimeError("Learner solution file was modified unexpectedly")
    if (exercise_dir / example_rel).read_bytes() != original_example_bytes:
        raise RuntimeError("Reference implementation file was modified unexpectedly")

    evidence = {
        "environment": {
            "platform": platform.platform(),
            "machine": platform.machine(),
            "cpu_count": os.cpu_count(),
        },
        "tool_versions": tool_versions,
        "tests_toml_counts": {"before": before_counts, "after": repo_after_counts},
        "stub_check": stub_check,
        "named_case_results": named_case_results,
        "micro_examples": micro_results,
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
    write_evidence(work_dir, evidence)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RuntimeError as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        sys.exit(1)
