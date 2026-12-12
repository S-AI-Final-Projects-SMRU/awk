#!/usr/bin/env python3
"""Isolated runner for exercises/practice/hello-world without altering learner files."""

import argparse
import hashlib
import json
import os
import pathlib
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import tomllib

EXERCISE_REL = pathlib.Path("exercises/practice/hello-world")


class RunnerError(RuntimeError):
    """Raised when configuration, execution, or integrity checks fail."""


class InterruptedRunError(RunnerError):
    """Raised when execution is interrupted by SIGINT or SIGTERM."""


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


def sha256_file(path: pathlib.Path) -> str:
    """Return the hexadecimal SHA-256 digest of a file."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_declared_path(exercise_dir: pathlib.Path, key: str, raw_path: str) -> pathlib.Path:
    """Resolve raw_path inside exercise_dir, rejecting traversal and missing files."""
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise RunnerError(f"files.{key}: empty or invalid path {raw_path!r}")

    pure = pathlib.PurePosixPath(raw_path)
    if pure.is_absolute() or ".." in pure.parts:
        raise RunnerError(f"files.{key}: path must stay inside exercise directory: {raw_path!r}")

    root_resolved = exercise_dir.resolve(strict=True)
    candidate = (root_resolved / pure).resolve(strict=False)
    if not candidate.is_relative_to(root_resolved):
        raise RunnerError(f"files.{key}: resolved path {candidate} escapes {root_resolved}")
    if not candidate.is_file():
        raise RunnerError(f"files.{key}: declared file does not exist: {raw_path!r}")
    return candidate


def resolve_config_paths(exercise_dir: pathlib.Path) -> dict[str, pathlib.Path]:
    """Read .meta/config.json and resolve solution, test, and example paths."""
    config_path = exercise_dir / ".meta" / "config.json"
    if not config_path.is_file():
        raise RunnerError(f"Missing metadata file: {config_path}")

    config = json.loads(config_path.read_text(encoding="utf-8"))
    files_obj = config.get("files")
    if not isinstance(files_obj, dict):
        raise RunnerError("config.json missing 'files' mapping")

    for req in ("solution", "test"):
        if not isinstance(files_obj.get(req), list) or not files_obj[req]:
            raise RunnerError(f"config.json missing non-empty files.{req} list")
    example_key = "example" if files_obj.get("example") else "exemplar"
    if not isinstance(files_obj.get(example_key), list) or not files_obj[example_key]:
        raise RunnerError("config.json missing non-empty files.example or files.exemplar list")

    root_resolved = exercise_dir.resolve(strict=True)
    for key, entries in files_obj.items():
        if not isinstance(entries, list):
            raise RunnerError(f"files.{key}: expected list")
        for raw in entries:
            validate_declared_path(exercise_dir, key, raw)

    return {
        "solution": validate_declared_path(exercise_dir, "solution", files_obj["solution"][0]).relative_to(root_resolved),
        "test": validate_declared_path(exercise_dir, "test", files_obj["test"][0]).relative_to(root_resolved),
        "example": validate_declared_path(exercise_dir, example_key, files_obj[example_key][0]).relative_to(root_resolved),
    }


def read_tests_toml(tests_toml_path: pathlib.Path) -> dict[str, object]:
    """Parse tests.toml via tomllib and derive enabled/excluded case counts."""
    with tests_toml_path.open("rb") as fh:
        data = tomllib.load(fh)

    enabled_descriptions = [
        details.get("description", uuid)
        for uuid, details in data.items()
        if details.get("include", True)
    ]
    included = len(enabled_descriptions)
    excluded = len(data) - included
    return {
        "included": included,
        "excluded": excluded,
        "total": len(data),
        "enabled_descriptions": enabled_descriptions,
    }


def parse_bats_test_names(bats_path: pathlib.Path) -> list[str]:
    """Extract @test titles from the Bats test file."""
    content = bats_path.read_text(encoding="utf-8")
    return re.findall(r'^\s*@test\s+"([^"]+)"\s+\{', content, flags=re.MULTILINE)


def parse_bats_tap(stdout: str) -> dict[str, object]:
    """Parse TAP output from Bats into planned, ran, passed, failed, skipped counts."""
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


def _run_interruptible(
    cmd: list[str],
    *,
    cwd: pathlib.Path,
    env: dict[str, str],
) -> subprocess.CompletedProcess[str]:
    """Run a child command in its own process group so signals clean up all descendants."""
    proc = subprocess.Popen(
        cmd,
        cwd=cwd,
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    try:
        stdout, stderr = proc.communicate()
    except BaseException:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            proc.communicate(timeout=2)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.communicate()
        raise
    return subprocess.CompletedProcess(cmd, proc.returncode, stdout, stderr)


def run_isolated(repo_root: pathlib.Path, exercise_dir: pathlib.Path) -> dict[str, object]:
    """Validate exercise_dir in a temporary copy while protecting original files."""
    env = preferred_env()
    paths = resolve_config_paths(exercise_dir)
    solution_rel = paths["solution"]
    test_rel = paths["test"]
    example_rel = paths["example"]

    protected = {
        str(solution_rel): exercise_dir / solution_rel,
        str(example_rel): exercise_dir / example_rel,
    }
    hashes_before = {name: sha256_file(path) for name, path in protected.items()}
    toml_info = read_tests_toml(exercise_dir / ".meta" / "tests.toml")
    declared_tests = parse_bats_test_names(exercise_dir / test_rel)

    def _handle_signal(signum, _frame):
        sig_name = signal.Signals(signum).name
        raise InterruptedRunError(f"Interrupted by {sig_name}")

    prev_sigterm = signal.signal(signal.SIGTERM, _handle_signal)
    prev_sigint = signal.signal(signal.SIGINT, _handle_signal)

    temp_root: pathlib.Path | None = None
    try:
        if toml_info["included"] == 0:
            raise RunnerError(
                f"Empty test selection: 0 enabled cases in {exercise_dir / '.meta' / 'tests.toml'}"
            )
        if not declared_tests:
            raise RunnerError(f"Zero-test suite: no @test cases found in {exercise_dir / test_rel}")
        if len(declared_tests) != toml_info["included"]:
            raise RunnerError(
                f"Test count mismatch: {len(declared_tests)} @test cases vs "
                f"{toml_info['included']} enabled in tests.toml"
            )

        temp_root = pathlib.Path(tempfile.mkdtemp(prefix="r06_t009_iso_"))
        run_tmp = temp_root / ".tmp"
        run_tmp.mkdir()
        temp_exercise = temp_root / EXERCISE_REL
        shutil.copytree(exercise_dir, temp_exercise)
        shutil.copytree(repo_root / "bin", temp_root / "bin")

        for dotdir in (".meta", ".docs"):
            if not (temp_exercise / dotdir).is_dir():
                raise RunnerError(f"Missing copied hidden directory: {dotdir}")

        shutil.copy2(temp_exercise / example_rel, temp_exercise / solution_rel)

        child_env = env.copy()
        child_env["TMPDIR"] = str(run_tmp)
        bats_env = child_env.copy()
        bats_env["BATS_RUN_SKIPPED"] = "true"
        bats_res = _run_interruptible(["bats", str(test_rel)], cwd=temp_exercise, env=bats_env)
        bats_counts = parse_bats_tap(bats_res.stdout)
        if bats_res.returncode != 0:
            raise RunnerError(
                f"Bats failed with exit code {bats_res.returncode}\n"
                f"stdout:\n{bats_res.stdout}\nstderr:\n{bats_res.stderr}"
            )
        if (
            bats_counts["planned"] == 0
            or bats_counts["ran"] == 0
            or bats_counts["ran"] != bats_counts["planned"]
            or bats_counts["ran"] != toml_info["included"]
            or bats_counts["failed"] != 0
            or bats_counts["skipped"] != 0
        ):
            raise RunnerError(f"Incomplete or failing Bats run: {bats_counts}")

        for desc in toml_info["enabled_descriptions"]:
            if not any(str(desc) in line for line in bats_counts["ok_lines"]):
                raise RunnerError(f"Expected enabled test {desc!r} did not pass")

        val_cmd = ["bin/validate_one_exercise", str(EXERCISE_REL)]
        val_res = _run_interruptible(val_cmd, cwd=temp_root, env=child_env)
        val_counts = parse_bats_tap(val_res.stdout)
        if val_res.returncode != 0:
            raise RunnerError(
                f"bin/validate_one_exercise failed with exit code {val_res.returncode}\n"
                f"stdout:\n{val_res.stdout}\nstderr:\n{val_res.stderr}"
            )
        if (
            val_counts["planned"] == 0
            or val_counts["ran"] == 0
            or val_counts["ran"] != val_counts["planned"]
            or val_counts["ran"] != toml_info["included"]
            or val_counts["failed"] != 0
            or val_counts["skipped"] != 0
        ):
            raise RunnerError(f"Incomplete or failing validate_one_exercise run: {val_counts}")

        result = {
            "exercise_dir": str(exercise_dir),
            "temp_root": str(temp_root),
            "resolved_paths": {k: str(v) for k, v in paths.items()},
            "tests_toml": toml_info,
            "bats": {
                "returncode": bats_res.returncode,
                "planned": bats_counts["planned"],
                "ran": bats_counts["ran"],
                "passed": bats_counts["passed"],
                "failed": bats_counts["failed"],
                "skipped": bats_counts["skipped"],
                "stdout": bats_res.stdout,
                "stderr": bats_res.stderr,
            },
            "validate_one_exercise": {
                "command": " ".join(val_cmd),
                "returncode": val_res.returncode,
                "planned": val_counts["planned"],
                "ran": val_counts["ran"],
                "passed": val_counts["passed"],
                "failed": val_counts["failed"],
                "skipped": val_counts["skipped"],
                "stdout": val_res.stdout,
                "stderr": val_res.stderr,
            },
        }
    finally:
        try:
            if temp_root is not None and temp_root.exists():
                shutil.rmtree(temp_root)
        finally:
            signal.signal(signal.SIGTERM, prev_sigterm)
            signal.signal(signal.SIGINT, prev_sigint)
            hashes_after = {name: sha256_file(path) for name, path in protected.items()}
            if hashes_after != hashes_before:
                raise RunnerError(
                    f"Protected file hash changed during run: before={hashes_before}, after={hashes_after}"
                )

    result["hashes_before"] = hashes_before
    result["hashes_after"] = hashes_after
    result["temp_cleaned_up"] = not temp_root.exists()
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Isolated runner for hello-world")
    parser.add_argument(
        "--exercise-dir",
        type=pathlib.Path,
        default=None,
        help="Optional exercise directory (defaults to exercises/practice/hello-world)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print structured JSON result to stdout",
    )
    args = parser.parse_args()
    repo_root = pathlib.Path(__file__).resolve().parents[2]
    exercise_dir = args.exercise_dir.resolve() if args.exercise_dir else (repo_root / EXERCISE_REL)

    result = run_isolated(repo_root, exercise_dir)
    if args.json:
        print(json.dumps(result))
    else:
        bats = result["bats"]
        val = result["validate_one_exercise"]
        print(
            f"[PASS] isolated runner: {bats['passed']}/{bats['ran']} Bats tests passed, "
            f"validate_one_exercise rc={val['returncode']} ({val['passed']}/{val['ran']} passed), "
            f"temp_cleaned={result['temp_cleaned_up']}"
        )
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (RunnerError, KeyboardInterrupt) as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        sys.exit(1)
