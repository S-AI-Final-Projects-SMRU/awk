#!/usr/bin/env python3
"""Validate house reference solution and verify single_verse mutation rejection."""

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib

EXERCISE_REL = pathlib.Path("exercises/practice/house")

MUTANT_SPECS = [
    {
        "name": "verse_2_omit_in",
        "verse": 2,
        "uuid": "ebc825ac-6e2b-4a5e-9afd-95732191c8da",
        "rejecting_test": "verse two - the malt that lay",
        "description": "In single_verse, omit trailing 'in' from verse 2 phrase (i == 1)",
        "target": 'while (i--) out = out Phrase[i] (i ? " " : ".")',
        "replacement": 'while (i--) out = out (i == 1 ? "the malt that lay" : Phrase[i]) (i ? " " : ".")',
        "expected_bats_passed": 4,
        "expected_bats_failed": 11,
    },
    {
        "name": "verse_3_wrong_verb",
        "verse": 3,
        "uuid": "1ed8bb0f-edb8-4bd1-b6d4-b64754fe4a60",
        "rejecting_test": "verse three - the rat that ate",
        "description": "In single_verse, swap verse 3 verb from 'ate' to 'killed' (i == 2)",
        "target": 'while (i--) out = out Phrase[i] (i ? " " : ".")',
        "replacement": 'while (i--) out = out (i == 2 ? "the rat that killed" : Phrase[i]) (i ? " " : ".")',
        "expected_bats_passed": 5,
        "expected_bats_failed": 10,
    },
    {
        "name": "verse_6_omit_tossed",
        "verse": 6,
        "uuid": "6312dc6f-ab0a-40c9-8a55-8d4e582beac4",
        "rejecting_test": "verse six - the cow with the crumpled horn",
        "description": "In single_verse, omit 'that tossed' from verse 6 phrase (i == 5)",
        "target": 'while (i--) out = out Phrase[i] (i ? " " : ".")',
        "replacement": 'while (i--) out = out (i == 5 ? "the cow with the crumpled horn" : Phrase[i]) (i ? " " : ".")',
        "expected_bats_passed": 6,
        "expected_bats_failed": 9,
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
    """Parse tests.toml via tomllib and verify canonical counts and target UUIDs."""
    with tests_toml_path.open("rb") as fh:
        data = tomllib.load(fh)

    included = sum(1 for details in data.values() if details.get("include", True))
    excluded = len(data) - included

    for spec in MUTANT_SPECS:
        uuid = spec["uuid"]
        if uuid not in data:
            raise RuntimeError(f"Missing UUID {uuid} in {tests_toml_path}")
        if not data[uuid].get("include", True):
            raise RuntimeError(f"UUID {uuid} unexpectedly excluded in {tests_toml_path}")

    return {"included": included, "excluded": excluded, "total": len(data)}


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
    """Parse TAP output from bats into counts and result lines."""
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
        "not_ok_lines": not_ok_lines,
    }


def run_checked(
    cmd: list[str],
    *,
    cwd: pathlib.Path,
    env: dict[str, str],
) -> subprocess.CompletedProcess[str]:
    """Run a subprocess and require exit status 0."""
    res = subprocess.run(cmd, cwd=cwd, env=env, text=True, capture_output=True)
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
    env: dict[str, str],
) -> dict[str, object]:
    """Verify learner stub matches git HEAD and fails all 15 Bats tests."""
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

    with tempfile.TemporaryDirectory(prefix="r06_t003_stub_") as tmpdir:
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
    if res.returncode == 0 or counts["ran"] != 15 or counts["failed"] != 15 or counts["passed"] != 0 or not has_msg:
        raise RuntimeError(
            f"Expected unsolved stub to fail all 15 tests, got rc={res.returncode}, counts={counts}"
        )
    print(f"[PASS] learner stub check: matches git HEAD and fails {counts['failed']}/15 Bats tests (rc={res.returncode})")
    return {
        "matches_git_head": matches_head,
        "bats_returncode": res.returncode,
        "bats_planned": counts["planned"],
        "bats_passed": counts["passed"],
        "bats_failed": counts["failed"],
        "has_unimplemented_message": has_msg,
    }


def run_mutation_experiment(
    spec: dict[str, object],
    exercise_dir: pathlib.Path,
    solution_rel: pathlib.Path,
    test_rel: pathlib.Path,
    example_rel: pathlib.Path,
    env: dict[str, str],
) -> dict[str, object]:
    """Run one single_verse mutation in an isolated scratch copy and verify detection."""
    orig_code = (exercise_dir / example_rel).read_text(encoding="utf-8")
    target = str(spec["target"])
    replacement = str(spec["replacement"])
    if target not in orig_code:
        raise RuntimeError(f"Mutation target not found in {example_rel}: {target}")
    mutated_code = orig_code.replace(target, replacement, 1)
    if mutated_code == orig_code:
        raise RuntimeError(f"Mutation {spec['name']} produced identical code")

    verse = int(spec["verse"])
    with tempfile.TemporaryDirectory(prefix=f"r06_t003_{spec['name']}_") as tmpdir:
        scratch_ex = pathlib.Path(tmpdir) / exercise_dir.name
        shutil.copytree(exercise_dir, scratch_ex)
        (scratch_ex / solution_rel).write_text(mutated_code, encoding="utf-8")

        boundary_checks = []
        for check_verse in sorted({1, verse - 1}):
            orig_res = run_checked(
                ["gawk", "-f", str(example_rel), "-v", f"start={check_verse}", "-v", f"end={check_verse}"],
                cwd=scratch_ex,
                env=env,
            )
            mut_res = run_checked(
                ["gawk", "-f", str(solution_rel), "-v", f"start={check_verse}", "-v", f"end={check_verse}"],
                cwd=scratch_ex,
                env=env,
            )
            if orig_res.stdout != mut_res.stdout:
                raise RuntimeError(
                    f"Mutant {spec['name']} changed earlier verse {check_verse}:\n"
                    f"orig={orig_res.stdout!r}\nmut={mut_res.stdout!r}"
                )
            boundary_checks.append(
                {
                    "start": check_verse,
                    "end": check_verse,
                    "identical": True,
                    "output": orig_res.stdout.strip(),
                }
            )

        orig_reject = run_checked(
            ["gawk", "-f", str(example_rel), "-v", f"start={verse}", "-v", f"end={verse}"],
            cwd=scratch_ex,
            env=env,
        )
        mut_reject = run_checked(
            ["gawk", "-f", str(solution_rel), "-v", f"start={verse}", "-v", f"end={verse}"],
            cwd=scratch_ex,
            env=env,
        )
        if orig_reject.stdout == mut_reject.stdout:
            raise RuntimeError(f"Mutant {spec['name']} matched original on smallest input start={verse}, end={verse}")

        bats_env = env.copy()
        bats_env["BATS_RUN_SKIPPED"] = "true"
        bats_res = subprocess.run(
            ["bats", str(test_rel)],
            cwd=scratch_ex,
            env=bats_env,
            text=True,
            capture_output=True,
        )

    counts = parse_bats_tap(bats_res.stdout)
    rejecting_test = str(spec["rejecting_test"])
    rejected_by_target = any(rejecting_test in line for line in counts["not_ok_lines"])
    if (
        bats_res.returncode == 0
        or counts["ran"] != 15
        or counts["passed"] != spec["expected_bats_passed"]
        or counts["failed"] != spec["expected_bats_failed"]
        or not rejected_by_target
    ):
        raise RuntimeError(
            f"Unexpected Bats result for mutant {spec['name']}: rc={bats_res.returncode}, "
            f"counts={counts}, rejected_by_target={rejected_by_target}"
        )

    print(
        f"[PASS] mutant {spec['name']}: smallest rejecting input start={verse},end={verse} "
        f"caught by '{rejecting_test}' (Bats: {counts['passed']} passed, {counts['failed']} failed)"
    )
    return {
        "name": spec["name"],
        "verse": verse,
        "uuid": spec["uuid"],
        "rejecting_test": rejecting_test,
        "description": spec["description"],
        "smallest_rejecting_input": {"start": verse, "end": verse},
        "earlier_verses_preserved": boundary_checks,
        "original_expected_output": orig_reject.stdout.strip(),
        "mutated_actual_output": mut_reject.stdout.strip(),
        "gawk_returncodes": {"original": orig_reject.returncode, "mutated": mut_reject.returncode},
        "bats_suite": {
            "returncode": bats_res.returncode,
            "planned": counts["planned"],
            "ran": counts["ran"],
            "passed": counts["passed"],
            "failed": counts["failed"],
            "skipped": counts["skipped"],
            "detected_by_named_test": rejected_by_target,
        },
    }


def write_evidence(work_dir: pathlib.Path, evidence: dict[str, object]) -> None:
    """Write structured JSON and plain-text summary evidence files."""
    (work_dir / "evidence.json").write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")

    lines = [
        "R06-T003 House Mutation and Validation Evidence",
        "=============================================",
        "",
        "Tool Versions:",
    ]
    for tool, version in evidence["tool_versions"].items():
        lines.append(f"  - {tool}: {version}")

    before = evidence["tests_toml_counts"]["before"]
    after = evidence["tests_toml_counts"]["after"]
    stub = evidence["stub_check"]
    ref_bats = evidence["reference_bats_counts"]
    val = evidence["validate_one_exercise"]

    lines.extend(
        [
            "",
            "tests.toml Counts:",
            f"  - before: included={before['included']}, excluded={before['excluded']}, total={before['total']}",
            f"  - after:  included={after['included']}, excluded={after['excluded']}, total={after['total']}",
            "",
            "Learner Stub Check:",
            f"  - matches_git_head={stub['matches_git_head']}, bats_returncode={stub['bats_returncode']}, "
            f"passed={stub['bats_passed']}, failed={stub['bats_failed']}, "
            f"has_unimplemented_message={stub['has_unimplemented_message']}",
            "",
            "Reference Solution Validation (in temporary copy):",
            f"  - bats: planned={ref_bats['planned']}, ran={ref_bats['ran']}, "
            f"passed={ref_bats['passed']}, failed={ref_bats['failed']}, skipped={ref_bats['skipped']}",
            f"  - validate_one_exercise: command={val['command']!r}, rc={val['returncode']}, "
            f"passed={val['passed']}/{val['ran']}",
            "",
            "Mutation Experiments:",
            f"  - overall_smallest_rejecting_input: start={evidence['smallest_rejecting_input']['start']}, "
            f"end={evidence['smallest_rejecting_input']['end']} ({evidence['smallest_rejecting_test']})",
        ]
    )
    for m in evidence["mutations"]:
        lines.extend(
            [
                "",
                f"  * {m['name']} (verse {m['verse']}, uuid={m['uuid']}):",
                f"    - rejecting_test: {m['rejecting_test']}",
                f"    - smallest_input: start={m['smallest_rejecting_input']['start']}, end={m['smallest_rejecting_input']['end']}",
                f"    - original_output: {m['original_expected_output']}",
                f"    - mutated_output:  {m['mutated_actual_output']}",
                f"    - bats_result: rc={m['bats_suite']['returncode']}, passed={m['bats_suite']['passed']}, "
                f"failed={m['bats_suite']['failed']}, detected={m['bats_suite']['detected_by_named_test']}",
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
    if before_counts["included"] != 11 or before_counts["excluded"] != 3:
        raise RuntimeError(f"Unexpected tests.toml counts before run: {before_counts}")

    original_solution_path = exercise_dir / solution_rel
    original_solution_bytes = original_solution_path.read_bytes()
    tool_versions = get_tool_versions(env)
    stub_check = verify_unsolved_stub(repo_root, exercise_dir, solution_rel, test_rel, env)

    with tempfile.TemporaryDirectory(prefix="r06_t003_ref_") as tmpdir:
        temp_root = pathlib.Path(tmpdir)
        temp_exercise = temp_root / EXERCISE_REL
        shutil.copytree(exercise_dir, temp_exercise)
        shutil.copytree(repo_root / "bin", temp_root / "bin")

        for dotdir in (".meta", ".docs"):
            if not (temp_exercise / dotdir).is_dir():
                raise RuntimeError(f"Missing copied hidden directory: {dotdir}")

        shutil.copy2(temp_exercise / example_rel, temp_exercise / solution_rel)

        bats_env = env.copy()
        bats_env["BATS_RUN_SKIPPED"] = "true"
        bats_res = run_checked(["bats", str(test_rel)], cwd=temp_exercise, env=bats_env)
        bats_counts = parse_bats_tap(bats_res.stdout)
        if (
            bats_counts["planned"] != 15
            or bats_counts["ran"] != 15
            or bats_counts["passed"] != 15
            or bats_counts["failed"] != 0
            or bats_counts["skipped"] != 0
        ):
            raise RuntimeError(f"Expected 15 passing non-skipped Bats tests, got {bats_counts}")

        for spec in MUTANT_SPECS:
            if not any(spec["rejecting_test"] in line for line in bats_counts["ok_lines"]):
                raise RuntimeError(f"Named test {spec['rejecting_test']!r} missing from passing Bats output")
        print(f"[PASS] reference Bats suite: {bats_counts['passed']}/15 passed, 0 failed, 0 skipped")

        val_cmd = ["bin/validate_one_exercise", str(EXERCISE_REL)]
        val_res = run_checked(val_cmd, cwd=temp_root, env=env)
        val_counts = parse_bats_tap(val_res.stdout)
        if val_counts["ran"] != 15 or val_counts["passed"] != 15 or val_counts["failed"] != 0:
            raise RuntimeError(f"Unexpected validate_one_exercise Bats counts: {val_counts}")
        print(f"[PASS] bin/validate_one_exercise succeeded (rc={val_res.returncode}, {val_counts['passed']}/15 passed)")

        temp_after_counts = count_tests_toml(temp_exercise / tests_toml_rel)

    mutations = [
        run_mutation_experiment(spec, exercise_dir, solution_rel, test_rel, example_rel, env)
        for spec in MUTANT_SPECS
    ]

    repo_after_counts = count_tests_toml(exercise_dir / tests_toml_rel)
    if repo_after_counts != before_counts or repo_after_counts != temp_after_counts:
        raise RuntimeError("tests.toml counts changed unexpectedly")
    if original_solution_path.read_bytes() != original_solution_bytes:
        raise RuntimeError("Learner solution file was modified unexpectedly")

    evidence = {
        "tool_versions": tool_versions,
        "tests_toml_counts": {"before": before_counts, "after": repo_after_counts},
        "stub_check": stub_check,
        "reference_bats_counts": {k: v for k, v in bats_counts.items() if k not in ("ok_lines", "not_ok_lines")},
        "validate_one_exercise": {
            "command": " ".join(val_cmd),
            "returncode": val_res.returncode,
            "ran": val_counts["ran"],
            "passed": val_counts["passed"],
            "failed": val_counts["failed"],
            "stdout": val_res.stdout,
            "stderr": val_res.stderr,
        },
        "smallest_rejecting_input": {"start": 2, "end": 2},
        "smallest_rejecting_test": "verse two - the malt that lay",
        "mutations": mutations,
        "learner_solution_unchanged": True,
    }
    write_evidence(work_dir, evidence)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RuntimeError as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        sys.exit(1)
