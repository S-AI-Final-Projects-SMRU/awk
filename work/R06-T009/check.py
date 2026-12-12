#!/usr/bin/env python3
"""Run all R06-T009 hello-world scenarios (including interrupted runs) and save evidence."""

import datetime
import hashlib
import importlib.util
import json
import os
import pathlib
import platform
import shutil
import signal
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True


def load_runner(repo_root: pathlib.Path):
    """Load tools/course_checks/r06-t009.py cleanly."""
    module_path = repo_root / "tools" / "course_checks" / "r06-t009.py"
    spec = importlib.util.spec_from_file_location("r06_t009_runner", module_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load {module_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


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


def snapshot_hashes(paths: dict[str, pathlib.Path]) -> dict[str, str]:
    """Compute SHA-256 digests for all protected repository files."""
    return {label: hashlib.sha256(path.read_bytes()).hexdigest() for label, path in paths.items()}


def assert_hashes_unchanged(
    scenario_name: str,
    baseline: dict[str, str],
    paths: dict[str, pathlib.Path],
) -> dict[str, str]:
    """Verify protected files remain byte-identical after a scenario."""
    current = snapshot_hashes(paths)
    if current != baseline:
        raise RuntimeError(
            f"Protected file integrity mismatch after {scenario_name}: "
            f"expected={baseline}, actual={current}"
        )
    return current


def verify_learner_head_and_stub_failure(
    repo_root: pathlib.Path,
    exercise_dir: pathlib.Path,
    runner,
    env: dict[str, str],
) -> dict[str, object]:
    """Verify hello-world.awk matches git HEAD and fails against test-hello-world.bats."""
    paths = runner.resolve_config_paths(exercise_dir)
    stub_rel = paths["solution"]
    test_rel = paths["test"]
    repo_stub_rel = (runner.EXERCISE_REL / stub_rel).as_posix()

    head_res = subprocess.run(
        ["git", "show", f"HEAD:{repo_stub_rel}"],
        cwd=repo_root,
        capture_output=True,
    )
    if head_res.returncode != 0:
        raise RuntimeError(f"Failed to read HEAD:{repo_stub_rel}: {head_res.stderr.decode()}")

    local_bytes = (exercise_dir / stub_rel).read_bytes()
    matches_head = local_bytes == head_res.stdout
    if not matches_head:
        raise RuntimeError(f"Learner file {repo_stub_rel} differs from git HEAD")

    temp_stub_root: pathlib.Path | None = None
    try:
        temp_stub_root = pathlib.Path(tempfile.mkdtemp(prefix="r06_t009_stub_"))
        temp_ex = temp_stub_root / exercise_dir.name
        shutil.copytree(exercise_dir, temp_ex)
        res = subprocess.run(
            ["bats", str(test_rel)],
            cwd=temp_ex,
            env=env,
            text=True,
            capture_output=True,
        )
        counts = runner.parse_bats_tap(res.stdout)
        if res.returncode == 0 or counts["failed"] == 0 or counts["passed"] != 0:
            raise RuntimeError(f"Expected unsolved stub to fail Bats, got rc={res.returncode}, {counts}")
    finally:
        if temp_stub_root is not None and temp_stub_root.exists():
            shutil.rmtree(temp_stub_root)

    return {
        "matches_git_head": matches_head,
        "bats_returncode": res.returncode,
        "planned": counts["planned"],
        "ran": counts["ran"],
        "passed": counts["passed"],
        "failed": counts["failed"],
        "temp_cleaned_up": not temp_stub_root.exists(),
    }


def run_scenario_a(
    runner_script: pathlib.Path,
    protected: dict[str, pathlib.Path],
    baseline_hashes: dict[str, str],
    env: dict[str, str],
) -> dict[str, object]:
    """Scenario A: real maintained reference must pass with exit code 0."""
    hashes_before = snapshot_hashes(protected)
    cmd = [sys.executable, str(runner_script), "--json"]
    try:
        proc = subprocess.run(
            cmd,
            cwd=runner_script.parents[2],
            env=env,
            text=True,
            capture_output=True,
        )
    finally:
        hashes_after = assert_hashes_unchanged("Scenario A", baseline_hashes, protected)

    if proc.returncode != 0:
        raise RuntimeError(f"Scenario A failed with rc={proc.returncode}:\n{proc.stdout}\n{proc.stderr}")

    details = json.loads(proc.stdout)
    print(
        f"[PASS] Scenario A (real reference): rc={proc.returncode}, "
        f"{details['bats']['passed']}/{details['bats']['ran']} passed, "
        f"validate_one_exercise rc={details['validate_one_exercise']['returncode']}"
    )
    return {
        "scenario": "A_real_reference",
        "command": f"python3 {runner_script.relative_to(runner_script.parents[2])} --json",
        "expected_behavior": "exit 0 and all enabled cases pass",
        "returncode": proc.returncode,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
        "tests_toml": details["tests_toml"],
        "bats": details["bats"],
        "validate_one_exercise": details["validate_one_exercise"],
        "temp_cleaned_up": details["temp_cleaned_up"],
        "hashes_before": hashes_before,
        "hashes_after": hashes_after,
        "hashes_unchanged": hashes_before == hashes_after,
        "passed_expectation": True,
    }


def run_scenario_b(
    runner_script: pathlib.Path,
    exercise_dir: pathlib.Path,
    protected: dict[str, pathlib.Path],
    baseline_hashes: dict[str, str],
    env: dict[str, str],
) -> dict[str, object]:
    """Scenario B: deliberately failing reference in a temp fixture must fail non-zero."""
    hashes_before = snapshot_hashes(protected)
    fixture_root: pathlib.Path | None = None
    try:
        fixture_root = pathlib.Path(tempfile.mkdtemp(prefix="r06_t009_scen_b_"))
        fixture_ex = fixture_root / "hello-world"
        fixture_tmp = fixture_root / "tmp"
        fixture_tmp.mkdir()
        shutil.copytree(exercise_dir, fixture_ex)
        (fixture_ex / ".meta" / "example.awk").write_text('BEGIN {print "Goodbye, Mars!"}\n', encoding="utf-8")

        sub_env = env.copy()
        sub_env["TMPDIR"] = str(fixture_tmp)
        cmd = [sys.executable, str(runner_script), "--exercise-dir", str(fixture_ex)]
        proc = subprocess.run(
            cmd,
            cwd=runner_script.parents[2],
            env=sub_env,
            text=True,
            capture_output=True,
        )
        runner_tmp_entries = [p.name for p in fixture_tmp.iterdir()]
    finally:
        if fixture_root is not None and fixture_root.exists():
            shutil.rmtree(fixture_root)
        hashes_after = assert_hashes_unchanged("Scenario B", baseline_hashes, protected)

    if proc.returncode == 0 or "Bats failed with exit code" not in proc.stderr:
        raise RuntimeError(
            f"Scenario B did not fail as expected: rc={proc.returncode}, stderr={proc.stderr!r}"
        )
    if runner_tmp_entries:
        raise RuntimeError(f"Scenario B leaked runner temp entries: {runner_tmp_entries}")

    print(
        f"[PASS] Scenario B (deliberately failing reference): rc={proc.returncode} "
        f"(rejected as expected), temp_cleaned={not fixture_root.exists()}"
    )
    return {
        "scenario": "B_failing_reference",
        "command": f"python3 {runner_script.relative_to(runner_script.parents[2])} --exercise-dir <temp_failing_fixture>",
        "expected_behavior": "non-zero exit code propagating Bats assertion failure",
        "returncode": proc.returncode,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
        "runner_temp_cleaned_up": not runner_tmp_entries,
        "temp_cleaned_up": not fixture_root.exists(),
        "hashes_before": hashes_before,
        "hashes_after": hashes_after,
        "hashes_unchanged": hashes_before == hashes_after,
        "passed_expectation": True,
    }


def run_scenario_c(
    runner_script: pathlib.Path,
    exercise_dir: pathlib.Path,
    protected: dict[str, pathlib.Path],
    baseline_hashes: dict[str, str],
    env: dict[str, str],
) -> dict[str, object]:
    """Scenario C: empty test selection in a temp fixture must fail non-zero."""
    hashes_before = snapshot_hashes(protected)
    fixture_root: pathlib.Path | None = None
    try:
        fixture_root = pathlib.Path(tempfile.mkdtemp(prefix="r06_t009_scen_c_"))
        fixture_ex = fixture_root / "hello-world"
        shutil.copytree(exercise_dir, fixture_ex)

        toml_path = fixture_ex / ".meta" / "tests.toml"
        toml_path.write_text(
            toml_path.read_text(encoding="utf-8") + "\ninclude = false\n",
            encoding="utf-8",
        )
        (fixture_ex / "test-hello-world.bats").write_text(
            "#!/usr/bin/env bats\nload bats-extra\n",
            encoding="utf-8",
        )

        cmd = [sys.executable, str(runner_script), "--exercise-dir", str(fixture_ex)]
        proc = subprocess.run(
            cmd,
            cwd=runner_script.parents[2],
            env=env,
            text=True,
            capture_output=True,
        )

        bats_empty = subprocess.run(
            ["bats", "test-hello-world.bats"],
            cwd=fixture_ex,
            env=env,
            text=True,
            capture_output=True,
        )
    finally:
        if fixture_root is not None and fixture_root.exists():
            shutil.rmtree(fixture_root)
        hashes_after = assert_hashes_unchanged("Scenario C", baseline_hashes, protected)

    if proc.returncode == 0 or "Empty test selection" not in proc.stderr:
        raise RuntimeError(
            f"Scenario C did not reject empty selection as expected: rc={proc.returncode}, stderr={proc.stderr!r}"
        )

    print(
        f"[PASS] Scenario C (empty test selection): runner rc={proc.returncode} "
        f"(zero-test selection rejected; informational direct bats empty rc={bats_empty.returncode}), "
        f"temp_cleaned={not fixture_root.exists()}"
    )
    return {
        "scenario": "C_empty_test_selection",
        "command": f"python3 {runner_script.relative_to(runner_script.parents[2])} --exercise-dir <temp_empty_fixture>",
        "expected_behavior": "runner exits non-zero detecting zero enabled/executed tests",
        "returncode": proc.returncode,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
        "direct_bats_empty_probe": {
            "informational_only": True,
            "returncode": bats_empty.returncode,
            "stdout": bats_empty.stdout,
            "stderr": bats_empty.stderr,
        },
        "temp_cleaned_up": not fixture_root.exists(),
        "hashes_before": hashes_before,
        "hashes_after": hashes_after,
        "hashes_unchanged": hashes_before == hashes_after,
        "passed_expectation": True,
    }


def run_scenario_d_interrupted(
    runner_script: pathlib.Path,
    exercise_dir: pathlib.Path,
    protected: dict[str, pathlib.Path],
    baseline_hashes: dict[str, str],
    env: dict[str, str],
) -> dict[str, object]:
    """Scenario D: interrupt runner mid-execution (SIGINT and SIGTERM) and verify cleanup + hashes."""
    hashes_before = snapshot_hashes(protected)
    signal_results: list[dict[str, object]] = []

    for sig in (signal.SIGINT, signal.SIGTERM):
        fixture_root: pathlib.Path | None = None
        try:
            fixture_root = pathlib.Path(tempfile.mkdtemp(prefix=f"r06_t009_scen_d_{sig.name}_"))
            fixture_ex = fixture_root / "hello-world"
            fixture_tmp = fixture_root / "tmp"
            fixture_tmp.mkdir()
            shutil.copytree(exercise_dir, fixture_ex)

            fixture_stub = fixture_ex / "hello-world.awk"
            fixture_ex_ref = fixture_ex / ".meta" / "example.awk"
            fixture_hashes_before = {
                "hello-world.awk": hashlib.sha256(fixture_stub.read_bytes()).hexdigest(),
                ".meta/example.awk": hashlib.sha256(fixture_ex_ref.read_bytes()).hexdigest(),
            }

            # Keep the temp Bats run active briefly so the signal hits while r06_t009_iso_* exists.
            (fixture_ex / "test-hello-world.bats").write_text(
                '#!/usr/bin/env bats\nload bats-extra\n\n@test "Say Hi!" {\n'
                '    sleep 5\n    run gawk -f hello-world.awk\n    assert_success\n'
                '    assert_output "Hello, World!"\n}\n',
                encoding="utf-8",
            )

            sub_env = env.copy()
            sub_env["TMPDIR"] = str(fixture_tmp)
            proc = subprocess.Popen(
                [sys.executable, str(runner_script), "--exercise-dir", str(fixture_ex)],
                cwd=runner_script.parents[2],
                env=sub_env,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )

            deadline = time.monotonic() + 5.0
            created_temp = False
            while time.monotonic() < deadline:
                if any(fixture_tmp.iterdir()):
                    created_temp = True
                    break
                if proc.poll() is not None:
                    break
                time.sleep(0.05)

            if not created_temp:
                proc.kill()
                proc.wait(timeout=5)
                raise RuntimeError(f"Runner did not enter temporary directory before {sig.name}")

            # Wait briefly so Bats starts sleeping inside the temporary directory before signaling.
            time.sleep(0.15)
            proc.send_signal(sig)
            stdout, stderr = proc.communicate(timeout=10)

            leaked_tmp = [p.name for p in fixture_tmp.iterdir()]
            fixture_hashes_after = {
                "hello-world.awk": hashlib.sha256(fixture_stub.read_bytes()).hexdigest(),
                ".meta/example.awk": hashlib.sha256(fixture_ex_ref.read_bytes()).hexdigest(),
            }
        finally:
            if fixture_root is not None and fixture_root.exists():
                shutil.rmtree(fixture_root)
            hashes_after = assert_hashes_unchanged(f"Scenario D ({sig.name})", baseline_hashes, protected)

        if proc.returncode == 0 or "Interrupted by" not in stderr:
            raise RuntimeError(
                f"Scenario D ({sig.name}) did not handle interruption cleanly: rc={proc.returncode}, stderr={stderr!r}"
            )
        if leaked_tmp:
            raise RuntimeError(f"Scenario D ({sig.name}) leaked temporary entries: {leaked_tmp}")
        if fixture_hashes_after != fixture_hashes_before:
            raise RuntimeError(f"Scenario D ({sig.name}) altered fixture file hashes")

        signal_results.append(
            {
                "signal": sig.name,
                "returncode": proc.returncode,
                "stdout": stdout,
                "stderr": stderr,
                "runner_temp_created_then_cleaned": created_temp and not leaked_tmp,
                "fixture_hashes_unchanged": fixture_hashes_after == fixture_hashes_before,
            }
        )
        print(
            f"[PASS] Scenario D (interrupted by {sig.name}): rc={proc.returncode}, "
            f"runner_temp_cleaned={not leaked_tmp}, fixture_hashes_unchanged=True"
        )

    return {
        "scenario": "D_interrupted_run",
        "expected_behavior": "non-zero exit on SIGINT/SIGTERM, temp cleanup, and unchanged hashes",
        "signals_tested": signal_results,
        "hashes_before": hashes_before,
        "hashes_after": hashes_after,
        "hashes_unchanged": hashes_before == hashes_after,
        "passed_expectation": True,
    }


def write_evidence(work_dir: pathlib.Path, evidence: dict[str, object]) -> None:
    """Save structured JSON and concise summary evidence files."""
    (work_dir / "evidence.json").write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")

    repo = evidence["repository"]
    scen_a = evidence["scenarios"]["A_real_reference"]
    scen_b = evidence["scenarios"]["B_failing_reference"]
    scen_c = evidence["scenarios"]["C_empty_test_selection"]
    scen_d = evidence["scenarios"]["D_interrupted_run"]
    stub = evidence["learner_stub_check"]
    bats_a = scen_a["bats"]
    val_a = scen_a["validate_one_exercise"]

    lines = [
        "R06-T009 Hello World Isolated Runner Evidence",
        "=============================================",
        "",
        "Execution Metadata:",
        f"  - assignment: {evidence['assignment']}",
        f"  - branch: {repo['branch']} (HEAD {repo['head_commit']})",
        f"  - timestamp_utc: {evidence['timestamp_utc']}",
        f"  - platform: {evidence['environment']['platform']} ({evidence['environment']['machine']})",
    ]
    for tool, ver in evidence["tool_versions"].items():
        lines.append(f"  - {tool}: {ver}")

    lines.extend(
        [
            "",
            "Dynamic Test Counts (Scenario A):",
            f"  - tests.toml: included={scen_a['tests_toml']['included']}, excluded={scen_a['tests_toml']['excluded']}, total={scen_a['tests_toml']['total']}",
            f"  - bats: rc={bats_a['returncode']}, planned={bats_a['planned']}, ran={bats_a['ran']}, passed={bats_a['passed']}, failed={bats_a['failed']}, skipped={bats_a['skipped']}",
            f"  - validate_one_exercise: rc={val_a['returncode']}, planned={val_a['planned']}, ran={val_a['ran']}, passed={val_a['passed']}, failed={val_a['failed']}, skipped={val_a['skipped']}",
            "",
            "Learner Stub Integrity:",
            f"  - matches_git_head={stub['matches_git_head']}, bats_rc={stub['bats_returncode']}, passed={stub['passed']}, failed={stub['failed']}",
            f"  - all_protected_hashes_unchanged={evidence['final_integrity']['all_unchanged']}",
        ]
    )
    for name, digest in evidence["final_integrity"]["hashes"].items():
        lines.append(f"  - sha256({name}): {digest}")

    lines.extend(
        [
            "",
            "Scenario Results:",
            f"  - Scenario A (real reference): rc={scen_a['returncode']}, passed={scen_a['passed_expectation']}, temp_cleaned={scen_a['temp_cleaned_up']}, hashes_unchanged={scen_a['hashes_unchanged']}",
            f"  - Scenario B (failing reference): rc={scen_b['returncode']}, passed={scen_b['passed_expectation']}, runner_temp_cleaned={scen_b['runner_temp_cleaned_up']}, temp_cleaned={scen_b['temp_cleaned_up']}, hashes_unchanged={scen_b['hashes_unchanged']}",
            f"  - Scenario C (empty test selection): runner rc={scen_c['returncode']}, direct_bats_empty_rc={scen_c['direct_bats_empty_probe']['returncode']} (informational), passed={scen_c['passed_expectation']}, temp_cleaned={scen_c['temp_cleaned_up']}, hashes_unchanged={scen_c['hashes_unchanged']}",
            f"  - Scenario D (interrupted run): passed={scen_d['passed_expectation']}, hashes_unchanged={scen_d['hashes_unchanged']}, signals={[s['signal'] + ':rc=' + str(s['returncode']) + ',cleaned=' + str(s['runner_temp_created_then_cleaned']) for s in scen_d['signals_tested']]}",
            "",
            "Summary:",
            f"  - Scenario A validated {bats_a['passed']}/{bats_a['ran']} enabled tests ('Say Hi!') via temporary substitution and bin/validate_one_exercise.",
            "  - Scenario B propagated the deliberately failing reference's non-zero exit code (rc=1) and cleaned up temp files.",
            f"  - Scenario C rejected the 0-test empty selection via the runner (rc={scen_c['returncode']}; direct empty-suite bats rc={scen_c['direct_bats_empty_probe']['returncode']} recorded as informational only).",
            "  - Scenario D interrupted active runner runs with SIGINT and SIGTERM, confirming cleanup, non-zero exit, and unchanged SHA-256 hashes.",
            "  - SHA-256 digests of hello-world.awk and .meta/example.awk remained identical before and after all scenarios.",
        ]
    )
    (work_dir / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    work_dir = pathlib.Path(__file__).resolve().parent
    repo_root = work_dir.parents[1]
    runner = load_runner(repo_root)
    runner_script = repo_root / "tools" / "course_checks" / "r06-t009.py"
    exercise_dir = repo_root / runner.EXERCISE_REL
    env = runner.preferred_env()

    paths = runner.resolve_config_paths(exercise_dir)
    protected = {
        str(paths["solution"]): exercise_dir / paths["solution"],
        str(paths["example"]): exercise_dir / paths["example"],
    }
    baseline_hashes = snapshot_hashes(protected)

    branch_res = subprocess.run(["git", "branch", "--show-current"], cwd=repo_root, text=True, capture_output=True)
    head_res = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=repo_root, text=True, capture_output=True)
    if branch_res.returncode != 0 or head_res.returncode != 0:
        raise RuntimeError("Failed to read git branch or HEAD commit")

    tool_versions = get_tool_versions(env)
    stub_check = verify_learner_head_and_stub_failure(repo_root, exercise_dir, runner, env)
    assert_hashes_unchanged("stub_check", baseline_hashes, protected)

    scen_a = run_scenario_a(runner_script, protected, baseline_hashes, env)
    scen_b = run_scenario_b(runner_script, exercise_dir, protected, baseline_hashes, env)
    scen_c = run_scenario_c(runner_script, exercise_dir, protected, baseline_hashes, env)
    scen_d = run_scenario_d_interrupted(runner_script, exercise_dir, protected, baseline_hashes, env)

    final_hashes = assert_hashes_unchanged("final", baseline_hashes, protected)
    evidence = {
        "assignment": "R06-T009",
        "repository": {
            "branch": branch_res.stdout.strip(),
            "head_commit": head_res.stdout.strip(),
            "exercise": str(runner.EXERCISE_REL),
        },
        "timestamp_utc": datetime.datetime.now(tz=datetime.timezone.utc).replace(microsecond=0).isoformat(),
        "environment": {
            "platform": platform.platform(),
            "machine": platform.machine(),
            "cpu_count": os.cpu_count(),
        },
        "tool_versions": tool_versions,
        "learner_stub_check": stub_check,
        "scenarios": {
            "A_real_reference": scen_a,
            "B_failing_reference": scen_b,
            "C_empty_test_selection": scen_c,
            "D_interrupted_run": scen_d,
        },
        "final_integrity": {
            "all_unchanged": final_hashes == baseline_hashes,
            "hashes": final_hashes,
        },
        "overall_status": "PASS",
    }
    write_evidence(work_dir, evidence)
    print("[PASS] all R06-T009 scenarios (including interrupted runs), hash checks, and cleanup checks passed")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RuntimeError as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        sys.exit(1)
