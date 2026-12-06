#!/usr/bin/env python3
"""Reusable check for simple-cipher validation and test-source reproducibility."""

import difflib
import hashlib
import importlib.util
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib

EXERCISE_REL = pathlib.Path("exercises/practice/simple-cipher")
NAMED_TESTS = [
    ("defc0050-e87d-4840-85e4-51a1ab9dd6aa", "Can generate a random key"),
    ("b8bdfbe1-bea3-41bb-a999-b41403f2b15d", "Can encode random"),
    ("3dff7f36-75db-46b4-ab70-644b3f38b81c", "Can decode random"),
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

    for uuid, label in NAMED_TESTS:
        if uuid not in data:
            raise RuntimeError(f"Missing UUID {uuid} ({label}) in {tests_toml_path}")
        if not data[uuid].get("include", True):
            raise RuntimeError(f"UUID {uuid} ({label}) is unexpectedly excluded")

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
    """Parse TAP output from bats into counts and per-test lines."""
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
    env: dict[str, str] | None = None,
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

    with tempfile.TemporaryDirectory() as tmpdir:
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
    if res.returncode == 0 or counts["ran"] == 0 or counts["failed"] != 16 or counts["passed"] != 0 or not has_msg:
        raise RuntimeError(
            f"Expected unsolved stub to fail all 16 tests, got rc={res.returncode}, counts={counts}"
        )
    return {
        "status": "passed",
        "matches_git_head": matches_head,
        "bats_returncode": res.returncode,
        "bats_planned": counts["planned"],
        "bats_passed": counts["passed"],
        "bats_failed": counts["failed"],
        "has_unimplemented_message": has_msg,
    }


def verify_named_gawk_cases(
    temp_exercise: pathlib.Path, solution_rel: pathlib.Path, env: dict[str, str]
) -> list[dict[str, object]]:
    """Directly verify random key generation, random encode, and random decode against reference AWK."""
    key_res = run_checked(["gawk", "-f", str(solution_rel)], cwd=temp_exercise, env=env)
    key = key_res.stdout.strip()
    key_valid = len(key) >= 100 and key.isalpha() and key.islower()
    if not key_valid:
        raise RuntimeError(f"Generated random key invalid: len={len(key)}, sample={key[:20]!r}")

    plaintext = "aaaaaaaaaa"
    enc_res = run_checked(
        ["gawk", "-v", f"key={key}", "-v", "type=encode", "-f", str(solution_rel)],
        cwd=temp_exercise,
        env=env,
        stdin=f"{plaintext}\n",
    )
    enc_out = enc_res.stdout.strip()
    enc_expected = key[:10]
    if enc_out != enc_expected:
        raise RuntimeError(f"Random encode mismatch: got {enc_out!r}, expected {enc_expected!r}")

    dec_res = run_checked(
        ["gawk", "-v", f"key={key}", "-v", "type=decode", "-f", str(solution_rel)],
        cwd=temp_exercise,
        env=env,
        stdin=f"{enc_expected}\n",
    )
    dec_out = dec_res.stdout.strip()
    if dec_out != plaintext:
        raise RuntimeError(f"Random decode mismatch: got {dec_out!r}, expected {plaintext!r}")

    return [
        {
            "case": "Can generate a random key",
            "uuid": "defc0050-e87d-4840-85e4-51a1ab9dd6aa",
            "input": "(no key)",
            "expected": "len >= 100 lowercase [a-z]+",
            "actual": f"len={len(key)}, lowercase_alpha={key_valid}, prefix={key[:10]!r}",
            "returncode": key_res.returncode,
            "passed": key_valid,
        },
        {
            "case": "Can encode random",
            "uuid": "b8bdfbe1-bea3-41bb-a999-b41403f2b15d",
            "input": f"plaintext={plaintext!r}, key_prefix={key[:10]!r}",
            "expected": enc_expected,
            "actual": enc_out,
            "returncode": enc_res.returncode,
            "passed": enc_out == enc_expected,
        },
        {
            "case": "Can decode random",
            "uuid": "3dff7f36-75db-46b4-ab70-644b3f38b81c",
            "input": f"ciphertext={enc_expected!r}, key_prefix={key[:10]!r}",
            "expected": plaintext,
            "actual": dec_out,
            "returncode": dec_res.returncode,
            "passed": dec_out == plaintext,
        },
    ]


def normalize_generated_lines(text: str) -> list[str]:
    """Normalize using bin/generate_tests's exact rule: drop lines containing 'generated on'."""
    return [line for line in text.strip().splitlines() if "generated on" not in line]


def generator_prerequisites(repo_root: pathlib.Path, exercise_dir: pathlib.Path) -> dict[str, object]:
    """Inspect generator template and local tooling availability without fabricating passes."""
    cache_dir = pathlib.Path(os.getenv("XDG_CACHE_HOME", os.path.expanduser("~/.cache")))
    specs_dir = cache_dir / "exercism/configlet/problem-specifications"
    return {
        "template_in_exercise_meta": (exercise_dir / ".meta" / "template.j2").exists(),
        "template_in_bin": (repo_root / "bin" / "template.j2").exists(),
        "jinja2_available": importlib.util.find_spec("jinja2") is not None,
        "problem_specs_available": specs_dir.exists(),
        "problem_specs_path": str(specs_dir),
    }


def run_independent_copy_check(
    copy_index: int,
    repo_root: pathlib.Path,
    exercise_dir: pathlib.Path,
    solution_rel: pathlib.Path,
    test_rel: pathlib.Path,
    example_rel: pathlib.Path,
    env: dict[str, str],
) -> dict[str, object]:
    """Run full supported validation and generator probe inside one fresh temp copy."""
    with tempfile.TemporaryDirectory(prefix=f"r06_t002_copy{copy_index}_") as tmpdir:
        temp_root = pathlib.Path(tmpdir)
        temp_ex = temp_root / EXERCISE_REL
        shutil.copytree(exercise_dir, temp_ex)
        shutil.copytree(repo_root / "bin", temp_root / "bin")

        for dotdir in (".meta", ".docs"):
            if not (temp_ex / dotdir).is_dir():
                raise RuntimeError(f"Copy {copy_index}: missing hidden directory {dotdir}")

        shutil.copy2(temp_ex / example_rel, temp_ex / solution_rel)

        named_cases = verify_named_gawk_cases(temp_ex, solution_rel, env)

        bats_env = env.copy()
        bats_env["BATS_RUN_SKIPPED"] = "true"
        bats_res = run_checked(["bats", str(test_rel)], cwd=temp_ex, env=bats_env)
        bats_counts = parse_bats_tap(bats_res.stdout)
        if (
            bats_counts["planned"] != 16
            or bats_counts["ran"] != 16
            or bats_counts["passed"] != 16
            or bats_counts["failed"] != 0
            or bats_counts["skipped"] != 0
        ):
            raise RuntimeError(f"Copy {copy_index}: unexpected Bats counts {bats_counts}")

        for _, test_name in NAMED_TESTS:
            if not any(test_name in line for line in bats_counts["ok_lines"]):
                raise RuntimeError(f"Copy {copy_index}: named test {test_name!r} missing from passing output")

        val_cmd = ["bin/validate_one_exercise", str(EXERCISE_REL)]
        val_res = run_checked(val_cmd, cwd=temp_root, env=env)
        val_counts = parse_bats_tap(val_res.stdout)
        if val_counts["ran"] != 16 or val_counts["passed"] != 16 or val_counts["failed"] != 0:
            raise RuntimeError(f"Copy {copy_index}: unexpected validate_one_exercise counts {val_counts}")

        gen_cmd = [sys.executable, "bin/generate_tests", str(EXERCISE_REL)]
        gen_res = subprocess.run(gen_cmd, cwd=temp_root, env=env, text=True, capture_output=True)

        bats_text = (temp_ex / test_rel).read_text(encoding="utf-8")
        temp_toml_counts = count_tests_toml(temp_ex / ".meta" / "tests.toml")

        return {
            "copy": copy_index,
            "temp_root": str(temp_root),
            "temp_toml_counts": temp_toml_counts,
            "named_gawk_cases": named_cases,
            "bats_counts": {k: v for k, v in bats_counts.items() if k != "ok_lines"},
            "validate_one_exercise": {
                "command": " ".join(val_cmd),
                "returncode": val_res.returncode,
                "ran": val_counts["ran"],
                "passed": val_counts["passed"],
                "failed": val_counts["failed"],
                "stdout": val_res.stdout,
                "stderr": val_res.stderr,
            },
            "generate_tests_probe": {
                "command": " ".join(gen_cmd),
                "returncode": gen_res.returncode,
                "stdout": gen_res.stdout,
                "stderr": gen_res.stderr,
            },
            "bats_sha256": hashlib.sha256(bats_text.encode("utf-8")).hexdigest(),
            "bats_normalized_lines": normalize_generated_lines(bats_text),
            "bats_test_count": sum(1 for line in bats_text.splitlines() if line.lstrip().startswith("@test ")),
            "named_cases_present": {
                name: (f'@test  "{name}"' in bats_text or f'@test "{name}"' in bats_text)
                for _, name in NAMED_TESTS
            },
        }


def run_all_checks(repo_root: pathlib.Path | None = None) -> dict[str, object]:
    """Execute all R06-T002 checks and return structured evidence."""
    if repo_root is None:
        repo_root = pathlib.Path(__file__).resolve().parents[2]
    exercise_dir = repo_root / EXERCISE_REL
    solution_rel, test_rel, example_rel = load_paths(exercise_dir)
    env = preferred_env()

    tests_toml_path = exercise_dir / ".meta" / "tests.toml"
    before_counts = count_tests_toml(tests_toml_path)
    if before_counts["included"] != 12 or before_counts["excluded"] != 0:
        raise RuntimeError(f"Unexpected tests.toml counts before run: {before_counts}")

    original_solution_path = exercise_dir / solution_rel
    original_solution_bytes = original_solution_path.read_bytes()

    tool_versions = get_tool_versions(env)
    prereqs = generator_prerequisites(repo_root, exercise_dir)
    stub_check = verify_unsolved_stub(repo_root, exercise_dir, solution_rel, test_rel, env)

    copy1 = run_independent_copy_check(1, repo_root, exercise_dir, solution_rel, test_rel, example_rel, env)
    copy2 = run_independent_copy_check(2, repo_root, exercise_dir, solution_rel, test_rel, example_rel, env)

    if copy1["temp_root"] == copy2["temp_root"]:
        raise RuntimeError("Temporary copies did not use independent directories")

    diff_lines = list(
        difflib.unified_diff(
            copy1["bats_normalized_lines"],
            copy2["bats_normalized_lines"],
            fromfile="copy1/" + str(test_rel),
            tofile="copy2/" + str(test_rel),
            lineterm="",
        )
    )
    if diff_lines:
        raise RuntimeError("Maintained test file differed between temporary copies:\n" + "\n".join(diff_lines))
    if copy1["bats_test_count"] != 16 or copy2["bats_test_count"] != 16:
        raise RuntimeError("Unexpected @test count in maintained Bats file")
    if not all(copy1["named_cases_present"].values()) or not all(copy2["named_cases_present"].values()):
        raise RuntimeError("One or more named cases missing from Bats file")

    after_counts = count_tests_toml(tests_toml_path)
    if after_counts != before_counts or copy1["temp_toml_counts"] != before_counts or copy2["temp_toml_counts"] != before_counts:
        raise RuntimeError("tests.toml counts changed unexpectedly")

    if original_solution_path.read_bytes() != original_solution_bytes:
        raise RuntimeError("Learner solution file was modified unexpectedly")

    has_template = bool(prereqs["template_in_exercise_meta"] or prereqs["template_in_bin"])
    gen_rcs = [copy1["generate_tests_probe"]["returncode"], copy2["generate_tests_probe"]["returncode"]]
    if has_template and any(rc != 0 for rc in gen_rcs):
        raise RuntimeError(f"Template exists but bin/generate_tests failed with return codes {gen_rcs}")

    if not has_template:
        if not prereqs["jinja2_available"] or not prereqs["problem_specs_available"]:
            gen_status = "unsupported_and_tooling_unavailable"
        else:
            gen_status = "unsupported_no_template"
    else:
        gen_status = "passed"

    for copy in (copy1, copy2):
        copy.pop("bats_normalized_lines", None)

    return {
        "tool_versions": tool_versions,
        "tests_toml_counts": {"before": before_counts, "after": after_counts},
        "check_statuses": {
            "tests_toml_canonical_counts": "passed",
            "learner_stub_unsolved": stub_check["status"],
            "copy_1_reference_validation": "passed",
            "copy_2_reference_validation": "passed",
            "two_copy_maintained_test_comparison": "passed",
            "bin_generate_tests_regeneration": gen_status,
        },
        "stub_check": stub_check,
        "generator_prerequisites": prereqs,
        "timestamp_normalization_rule": "Drop lines containing 'generated on' (matching bin/generate_tests lines 152-153)",
        "independent_copies": [copy1, copy2],
        "normalized_diff_line_count": len(diff_lines),
        "learner_solution_unchanged": True,
    }


def main() -> int:
    evidence = run_all_checks()
    print(f"[PASS] tests.toml: {evidence['tests_toml_counts']['before']['included']} included, 0 excluded")
    print(f"[PASS] learner stub check: matches git HEAD and fails {evidence['stub_check']['bats_failed']}/16 Bats tests")
    for copy in evidence["independent_copies"]:
        print(
            f"[PASS] copy {copy['copy']} ({copy['temp_root']}): "
            f"validate_one_exercise rc={copy['validate_one_exercise']['returncode']}, "
            f"{copy['bats_counts']['passed']}/16 Bats tests passed"
        )
    print(
        f"[PASS] two-copy comparison: diff_lines={evidence['normalized_diff_line_count']}, "
        f"sha256={evidence['independent_copies'][0]['bats_sha256']}"
    )
    gen_status = evidence["check_statuses"]["bin_generate_tests_regeneration"]
    print(
        f"[INFO] bin/generate_tests regeneration status: {gen_status} "
        f"(template_in_meta={evidence['generator_prerequisites']['template_in_exercise_meta']}, "
        f"jinja2_available={evidence['generator_prerequisites']['jinja2_available']}, "
        f"problem_specs_available={evidence['generator_prerequisites']['problem_specs_available']})"
    )
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RuntimeError as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        sys.exit(1)
