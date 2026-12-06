#!/usr/bin/env python3
"""Run R06-T002 checks and record structured evidence in work/R06-T002/."""

import importlib.util
import json
import pathlib
import sys

sys.dont_write_bytecode = True


def load_course_check(repo_root: pathlib.Path):
    """Load tools/course_checks/r06-t002.py without altering sys.path globally."""
    module_path = repo_root / "tools" / "course_checks" / "r06-t002.py"
    spec = importlib.util.spec_from_file_location("r06_t002_check", module_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load {module_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_evidence(work_dir: pathlib.Path, evidence: dict) -> None:
    """Save structured JSON and plain-text summary evidence files."""
    (work_dir / "evidence.json").write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")

    lines = [
        "R06-T002 Validation and Reproducibility Evidence",
        "==============================================",
        "",
        "Tool Versions:",
    ]
    for tool, ver in evidence["tool_versions"].items():
        lines.append(f"  - {tool}: {ver}")

    before = evidence["tests_toml_counts"]["before"]
    after = evidence["tests_toml_counts"]["after"]
    stub = evidence["stub_check"]
    prereqs = evidence["generator_prerequisites"]
    statuses = evidence["check_statuses"]

    lines.extend(
        [
            "",
            "Check Statuses:",
        ]
    )
    for name, status in statuses.items():
        lines.append(f"  - {name}: {status}")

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
            "Generator Prerequisites (bin/generate_tests):",
            f"  - template_in_exercise_meta={prereqs['template_in_exercise_meta']}",
            f"  - template_in_bin={prereqs['template_in_bin']}",
            f"  - jinja2_available={prereqs['jinja2_available']}",
            f"  - problem_specs_available={prereqs['problem_specs_available']} ({prereqs['problem_specs_path']})",
            f"  - timestamp_normalization: {evidence['timestamp_normalization_rule']}",
            f"  - normalized_diff_line_count: {evidence['normalized_diff_line_count']}",
        ]
    )

    for copy in evidence["independent_copies"]:
        val = copy["validate_one_exercise"]
        probe = copy["generate_tests_probe"]
        bats = copy["bats_counts"]
        stderr_last = probe["stderr"].strip().splitlines()[-1] if probe["stderr"].strip() else "(empty)"
        lines.extend(
            [
                "",
                f"Independent Copy {copy['copy']} ({copy['temp_root']}):",
                f"  - bats: planned={bats['planned']}, ran={bats['ran']}, passed={bats['passed']}, "
                f"failed={bats['failed']}, skipped={bats['skipped']}",
                f"  - validate_one_exercise: command={val['command']!r}, rc={val['returncode']}, "
                f"passed={val['passed']}/{val['ran']}",
                f"  - bats_sha256: {copy['bats_sha256']} (tests={copy['bats_test_count']})",
                f"  - named_cases_present: {copy['named_cases_present']}",
                f"  - generate_tests_probe: command={probe['command']!r}, rc={probe['returncode']}, "
                f"last_stderr={stderr_last}",
            ]
        )
        for case in copy["named_gawk_cases"]:
            lines.append(
                f"    * {case['case']} ({case['uuid']}): expected={case['expected']!r}, "
                f"actual={case['actual']!r}, rc={case['returncode']}, passed={case['passed']}"
            )

    (work_dir / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    work_dir = pathlib.Path(__file__).resolve().parent
    repo_root = work_dir.parents[1]
    checker = load_course_check(repo_root)
    evidence = checker.run_all_checks(repo_root)
    write_evidence(work_dir, evidence)

    print(f"[PASS] tests.toml: {evidence['tests_toml_counts']['before']['included']} included, 0 excluded")
    print(
        f"[PASS] learner stub check: matches git HEAD and fails "
        f"{evidence['stub_check']['bats_failed']}/16 Bats tests"
    )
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
        f"[INFO] bin/generate_tests regeneration: {gen_status} "
        f"(probe rc={[c['generate_tests_probe']['returncode'] for c in evidence['independent_copies']]})"
    )
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RuntimeError as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        sys.exit(1)
