#!/usr/bin/env python3
"""Validate variable-length-quantity canonical cases and reference solution."""

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib

EXERCISE_REL = pathlib.Path("exercises/practice/variable-length-quantity")

TARGET_CASES = [
    ("35c9db2e-f781-4c52-b73b-8e76427defd0", "encode zero", "00", "00"),
    ("be44d299-a151-4604-a10e-d4b867f41540", "encode arbitrary single byte", "40", "40"),
    ("890bc344-cb80-45af-b316-6806a6971e81", "encode asymmetric single byte", "53", "53"),
]


def preferred_env() -> dict[str, str]:
    """Build environment with Homebrew bin paths first so bash 4+ is preferred."""
    env = os.environ.copy()
    path_parts = [p for p in env.get("PATH", "").split(os.pathsep) if p]
    for prefix in ("/opt/homebrew/bin", "/usr/local/bin"):
        if pathlib.Path(prefix).is_dir() and prefix not in path_parts:
            path_parts.insert(0, prefix)
        elif prefix in path_parts:
            path_parts.remove(prefix)
            path_parts.insert(0, prefix)
    # Keep /opt/homebrew/bin ahead of /usr/local/bin if both exist.
    ordered: list[str] = []
    for p in ("/opt/homebrew/bin", "/usr/local/bin"):
        if pathlib.Path(p).is_dir() and p not in ordered:
            ordered.append(p)
    for p in path_parts:
        if p not in ordered:
            ordered.append(p)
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
    """Parse tests.toml via tomllib and count included and excluded entries."""
    with tests_toml_path.open("rb") as fh:
        data = tomllib.load(fh)

    included = 0
    excluded = 0
    for details in data.values():
        if details.get("include", True):
            included += 1
        else:
            excluded += 1

    for uuid, _, _, _ in TARGET_CASES:
        if uuid not in data:
            raise RuntimeError(f"Missing target UUID {uuid} in {tests_toml_path}")
        if not data[uuid].get("include", True):
            raise RuntimeError(f"Target UUID {uuid} unexpectedly excluded in {tests_toml_path}")
        if not data[uuid].get("comment"):
            raise RuntimeError(f"Missing comment for UUID {uuid} in {tests_toml_path}")

    return {"included": included, "excluded": excluded, "total": included + excluded}


def get_tool_versions(env: dict[str, str]) -> dict[str, str]:
    """Collect versions of gawk, bats, jq, python, and bash via subprocesses."""
    commands = {
        "gawk": ["gawk", "--version"],
        "bats": ["bats", "--version"],
        "jq": ["jq", "--version"],
        "python": [sys.executable, "--version"],
        "bash": ["bash", "--version"],
    }
    versions: dict[str, str] = {}
    for name, cmd in commands.items():
        res = subprocess.run(cmd, env=env, text=True, capture_output=True)
        if res.returncode != 0:
            raise RuntimeError(f"Failed to query {name} version: {res.stderr.strip()}")
        output = (res.stdout or res.stderr).strip().splitlines()
        versions[name] = output[0] if output else "unknown"
    return versions


def run_checked(
    cmd: list[str],
    *,
    cwd: pathlib.Path,
    env: dict[str, str] | None = None,
    stdin: str | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a subprocess and verify a zero exit status."""
    result = subprocess.run(
        cmd,
        cwd=cwd,
        env=env,
        input=stdin,
        text=True,
        capture_output=True,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"Command {cmd!r} failed with exit code {result.returncode}\n"
            f"stdout:\n{result.stdout}\n"
            f"stderr:\n{result.stderr}"
        )
    return result


def parse_bats_tap(stdout: str) -> dict[str, int]:
    """Parse Bats TAP output into plan and test counts."""
    lines = stdout.splitlines()
    plan_count = None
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
        "planned": plan_count or 0,
        "ran": ran_count,
        "passed": len(ok_lines),
        "failed": len(not_ok_lines),
        "skipped": len(skipped_lines),
    }


def verify_unsolved_stub(
    repo_root: pathlib.Path,
    exercise_dir: pathlib.Path,
    solution_rel: pathlib.Path,
    test_rel: pathlib.Path,
    env: dict[str, str],
) -> dict[str, object]:
    """Verify the learner stub matches git HEAD and fails all Bats tests."""
    repo_solution_rel = (EXERCISE_REL / solution_rel).as_posix()
    head_res = subprocess.run(
        ["git", "show", f"HEAD:{repo_solution_rel}"],
        cwd=repo_root,
        capture_output=True,
    )
    if head_res.returncode != 0:
        raise RuntimeError(f"Failed to read HEAD:{repo_solution_rel}: {head_res.stderr.decode()}")

    local_bytes = (exercise_dir / solution_rel).read_bytes()
    matches_head = local_bytes == head_res.stdout
    if not matches_head:
        raise RuntimeError(f"Learner stub {repo_solution_rel} differs from git HEAD")

    with tempfile.TemporaryDirectory() as tmpdir:
        temp_stub_dir = pathlib.Path(tmpdir) / exercise_dir.name
        shutil.copytree(exercise_dir, temp_stub_dir)

        bats_env = env.copy()
        bats_env["BATS_RUN_SKIPPED"] = "true"
        stub_res = subprocess.run(
            ["bats", str(test_rel)],
            cwd=temp_stub_dir,
            env=bats_env,
            text=True,
            capture_output=True,
        )

    counts = parse_bats_tap(stub_res.stdout)
    has_stub_msg = "Implement this solution" in stub_res.stdout
    if stub_res.returncode == 0 or counts["failed"] != 32 or counts["passed"] != 0 or not has_stub_msg:
        raise RuntimeError(
            f"Expected unsolved learner stub to fail all 32 tests, got rc={stub_res.returncode}, "
            f"counts={counts}, has_stub_msg={has_stub_msg}"
        )

    print(
        f"[PASS] learner stub check: matches git HEAD and fails {counts['failed']}/32 Bats tests "
        f"(rc={stub_res.returncode})"
    )
    return {
        "matches_git_head": matches_head,
        "bats_returncode": stub_res.returncode,
        "bats_planned": counts["planned"],
        "bats_passed": counts["passed"],
        "bats_failed": counts["failed"],
        "has_unimplemented_message": has_stub_msg,
    }


def write_evidence(work_dir: pathlib.Path, evidence: dict) -> None:
    """Save structured JSON and plain-text summary evidence files."""
    json_path = work_dir / "evidence.json"
    json_path.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")

    lines = [
        "R06-T001 Validation Evidence",
        "============================",
        "",
        "Tool Versions:",
    ]
    for tool, version in evidence["tool_versions"].items():
        lines.append(f"  - {tool}: {version}")

    before = evidence["tests_toml_counts"]["before"]
    after = evidence["tests_toml_counts"]["after"]
    bats = evidence["bats_counts"]
    stub = evidence["stub_check"]
    lines.extend(
        [
            "",
            "tests.toml Counts:",
            f"  - before: included={before['included']}, excluded={before['excluded']}, total={before['total']}",
            f"  - after:  included={after['included']}, excluded={after['excluded']}, total={after['total']}",
            "",
            "Learner Stub Check (unmodified stub):",
            f"  - matches_git_head={stub['matches_git_head']}, bats_returncode={stub['bats_returncode']}, "
            f"passed={stub['bats_passed']}, failed={stub['bats_failed']}, "
            f"has_unimplemented_message={stub['has_unimplemented_message']}",
            "",
            "Bats Suite Counts (substituted reference):",
            f"  - planned={bats['planned']}, ran={bats['ran']}, passed={bats['passed']}, "
            f"failed={bats['failed']}, skipped={bats['skipped']}",
            "",
            "Investigated UUID Results (action=encode):",
        ]
    )
    for case in evidence["cases"]:
        lines.append(
            f"  - {case['uuid']} ({case['test_name']}): "
            f"input={case['input']!r} expected={case['expected']!r} "
            f"actual={case['actual']!r} rc={case['returncode']} passed={case['passed']}"
        )

    val = evidence["validate_one_exercise"]
    lines.extend(
        [
            "",
            "bin/validate_one_exercise (in temporary copy):",
            f"  - command: {val['command']}",
            f"  - returncode: {val['returncode']}",
            f"  - stdout: {val['stdout'].strip() or '(empty)'}",
            f"  - stderr: {val['stderr'].strip() or '(empty)'}",
        ]
    )
    (work_dir / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    work_dir = pathlib.Path(__file__).resolve().parent
    repo_root = work_dir.parents[1]
    exercise_dir = repo_root / EXERCISE_REL
    solution_rel, test_rel, example_rel = load_paths(exercise_dir)
    env = preferred_env()

    tests_toml_rel = pathlib.Path(".meta/tests.toml")
    before_counts = count_tests_toml(exercise_dir / tests_toml_rel)
    if before_counts["included"] != 31 or before_counts["excluded"] != 0:
        raise RuntimeError(f"Unexpected tests.toml counts before run: {before_counts}")

    original_solution_path = exercise_dir / solution_rel
    original_solution_bytes = original_solution_path.read_bytes()
    tool_versions = get_tool_versions(env)
    stub_check = verify_unsolved_stub(repo_root, exercise_dir, solution_rel, test_rel, env)

    case_results: list[dict[str, object]] = []
    with tempfile.TemporaryDirectory() as tmpdir:
        temp_root = pathlib.Path(tmpdir)
        temp_exercise = temp_root / EXERCISE_REL
        shutil.copytree(exercise_dir, temp_exercise)
        shutil.copytree(repo_root / "bin", temp_root / "bin")

        for required_dotdir in (".meta", ".docs"):
            if not (temp_exercise / required_dotdir).is_dir():
                raise RuntimeError(f"Missing copied dotdir: {required_dotdir}")

        temp_solution = temp_exercise / solution_rel
        temp_example = temp_exercise / example_rel
        shutil.copy2(temp_example, temp_solution)

        for uuid, test_name, inp, expected in TARGET_CASES:
            res = run_checked(
                ["gawk", "-f", str(solution_rel), "-v", "action=encode"],
                cwd=temp_exercise,
                env=env,
                stdin=f"{inp}\n",
            )
            actual = res.stdout.strip()
            passed = actual == expected
            case_results.append(
                {
                    "uuid": uuid,
                    "test_name": test_name,
                    "action": "encode",
                    "input": inp,
                    "expected": expected,
                    "actual": actual,
                    "returncode": res.returncode,
                    "passed": passed,
                }
            )
            if not passed:
                raise RuntimeError(
                    f"UUID {uuid} failed: input {inp!r} produced {actual!r}, expected {expected!r}"
                )
            print(f"[PASS] {uuid}: encode {inp!r} -> {actual!r}")

        bats_env = env.copy()
        bats_env["BATS_RUN_SKIPPED"] = "true"
        bats_res = run_checked(
            ["bats", str(test_rel)],
            cwd=temp_exercise,
            env=bats_env,
        )
        bats_counts = parse_bats_tap(bats_res.stdout)
        if (
            bats_counts["planned"] != 32
            or bats_counts["ran"] != 32
            or bats_counts["passed"] != 32
            or bats_counts["failed"] != 0
            or bats_counts["skipped"] != 0
        ):
            raise RuntimeError(f"Expected 32 passing non-skipped Bats tests, got {bats_counts}\n{bats_res.stdout}")
        print(
            f"[PASS] temporary Bats suite: {bats_counts['passed']} passed, "
            f"{bats_counts['failed']} failed, {bats_counts['skipped']} skipped "
            f"(ran {bats_counts['ran']})"
        )

        val_cmd = ["bin/validate_one_exercise", str(EXERCISE_REL)]
        val_res = subprocess.run(
            val_cmd,
            cwd=temp_root,
            env=env,
            text=True,
            capture_output=True,
        )

        temp_after_counts = count_tests_toml(temp_exercise / tests_toml_rel)
        if temp_after_counts["included"] != 31 or temp_after_counts["excluded"] != 0:
            raise RuntimeError(f"Unexpected temp tests.toml counts after run: {temp_after_counts}")

    repo_after_counts = count_tests_toml(exercise_dir / tests_toml_rel)
    if repo_after_counts != before_counts or repo_after_counts != temp_after_counts:
        raise RuntimeError(
            f"tests.toml counts changed: before={before_counts}, "
            f"temp_after={temp_after_counts}, repo_after={repo_after_counts}"
        )

    if original_solution_path.read_bytes() != original_solution_bytes:
        raise RuntimeError("Learner solution file was modified unexpectedly")

    evidence = {
        "tool_versions": tool_versions,
        "tests_toml_counts": {
            "before": before_counts,
            "after": repo_after_counts,
        },
        "stub_check": stub_check,
        "bats_counts": bats_counts,
        "cases": case_results,
        "validate_one_exercise": {
            "command": " ".join(val_cmd),
            "returncode": val_res.returncode,
            "stdout": val_res.stdout,
            "stderr": val_res.stderr,
        },
    }
    write_evidence(work_dir, evidence)

    if val_res.returncode != 0:
        hint = ""
        if "readarray: command not found" in val_res.stderr:
            hint = "\nHint: install bash 4+ (e.g., `brew install bash`) so `readarray` is available on PATH."
        raise RuntimeError(
            f"Command {val_cmd!r} failed inside temporary copy with exit code {val_res.returncode}\n"
            f"stdout:\n{val_res.stdout}\n"
            f"stderr:\n{val_res.stderr}{hint}"
        )

    print(val_res.stdout.strip())
    print("[PASS] bin/validate_one_exercise succeeded inside temporary copy")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RuntimeError as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        sys.exit(1)
