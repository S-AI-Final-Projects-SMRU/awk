#!/usr/bin/env python3
"""Validate variable-length-quantity canonical cases and reference solution."""

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

EXERCISE_REL = pathlib.Path("exercises/practice/variable-length-quantity")

TARGET_CASES = [
    ("35c9db2e-f781-4c52-b73b-8e76427defd0", "00", "00"),
    ("be44d299-a151-4604-a10e-d4b867f41540", "40", "40"),
    ("890bc344-cb80-45af-b316-6806a6971e81", "53", "53"),
]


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


def main() -> int:
    repo_root = pathlib.Path(__file__).resolve().parents[2]
    exercise_dir = repo_root / EXERCISE_REL
    solution_rel, test_rel, example_rel = load_paths(exercise_dir)

    original_solution_path = exercise_dir / solution_rel
    original_solution_bytes = original_solution_path.read_bytes()

    with tempfile.TemporaryDirectory() as tmpdir:
        temp_exercise = pathlib.Path(tmpdir) / exercise_dir.name
        shutil.copytree(exercise_dir, temp_exercise)

        for required_dotdir in (".meta", ".docs"):
            if not (temp_exercise / required_dotdir).is_dir():
                raise RuntimeError(f"Missing copied dotdir: {required_dotdir}")

        temp_solution = temp_exercise / solution_rel
        temp_example = temp_exercise / example_rel
        shutil.copy2(temp_example, temp_solution)

        for uuid, inp, expected in TARGET_CASES:
            res = run_checked(
                ["gawk", "-f", str(solution_rel), "-v", "action=encode"],
                cwd=temp_exercise,
                stdin=f"{inp}\n",
            )
            actual = res.stdout.strip()
            if actual != expected:
                raise RuntimeError(
                    f"UUID {uuid} failed: input {inp!r} produced {actual!r}, expected {expected!r}"
                )
            print(f"[PASS] {uuid}: encode {inp!r} -> {actual!r}")

        bats_env = os.environ.copy()
        bats_env["BATS_RUN_SKIPPED"] = "true"
        bats_res = run_checked(
            ["bats", str(test_rel)],
            cwd=temp_exercise,
            env=bats_env,
        )
        tap_lines = bats_res.stdout.splitlines()
        ok_count = sum(1 for line in tap_lines if line.startswith("ok "))
        not_ok_count = sum(1 for line in tap_lines if line.startswith("not ok "))
        if ok_count == 0 or not_ok_count > 0:
            raise RuntimeError(
                f"Unexpected Bats results (ok={ok_count}, not ok={not_ok_count}):\n{bats_res.stdout}"
            )
        print(f"[PASS] temporary Bats suite: {ok_count} passed, {not_ok_count} failed")

    if original_solution_path.read_bytes() != original_solution_bytes:
        raise RuntimeError("Learner solution file was modified unexpectedly")

    validate_cmd = ["bin/validate_one_exercise", str(EXERCISE_REL)]
    val_res = run_checked(validate_cmd, cwd=repo_root)
    print(val_res.stdout.strip())
    print("[PASS] bin/validate_one_exercise succeeded")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RuntimeError as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        sys.exit(1)
