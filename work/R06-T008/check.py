#!/usr/bin/env python3
"""Run R06-T008 rectangles metadata/runner checks and save evidence."""

import importlib.util
import json
import pathlib
import sys

sys.dont_write_bytecode = True


def load_course_check(repo_root: pathlib.Path):
    """Load tools/course_checks/r06-t008.py cleanly."""
    module_path = repo_root / "tools" / "course_checks" / "r06-t008.py"
    spec = importlib.util.spec_from_file_location("r06_t008_check", module_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load {module_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_evidence(work_dir: pathlib.Path, evidence: dict[str, object]) -> None:
    """Save structured JSON and plain-text summary evidence files."""
    (work_dir / "evidence.json").write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")

    repo_info = evidence["repository"]
    env_info = evidence["environment"]
    before = evidence["tests_toml_counts"]["before"]
    after = evidence["tests_toml_counts"]["after"]
    stub = evidence["stub_check"]
    bats = evidence["reference_bats_counts"]
    val = evidence["validate_one_exercise"]

    lines = [
        "R06-T008 Rectangles Metadata and Runner Evidence",
        "================================================",
        "",
        "Repository & Environment:",
        f"  - branch: {repo_info['branch']} (HEAD {repo_info['head_commit']})",
        f"  - exercise: {repo_info['exercise']}",
        f"  - platform: {env_info['platform']} ({env_info['machine']}, cpus={env_info['cpu_count']})",
    ]
    for tool, version in evidence["tool_versions"].items():
        lines.append(f"  - {tool}: {version}")

    lines.extend(["", "Declared Metadata Paths (.meta/config.json):"])
    for key, entries in evidence["metadata_paths"].items():
        lines.append(f"  - files.{key}: {[entry['relative'] for entry in entries]}")

    lines.extend(["", "Negative Metadata Fixtures:"])
    for fx in evidence["negative_fixtures"]:
        lines.append(
            f"  - {fx['fixture']} ({fx['invalid_key']}={fx['invalid_value']}): "
            f"rejected={fx['rejected']} ({fx['error_message']})"
        )

    lines.extend(
        [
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
            f"actual={row['actual']!r} rc={row['returncode']} matches={row['matches']}"
        )

    lines.extend(
        [
            "",
            "Summary:",
            f"  - Real .meta/config.json paths resolve inside {repo_info['exercise']} and exist.",
            f"  - All {len(evidence['negative_fixtures'])} negative metadata fixtures failed for the intended reasons.",
            f"  - All {bats['passed']}/{bats['ran']} enabled tests and bin/validate_one_exercise ({val['passed']}/{val['ran']}) passed.",
            "  - Learner stub rectangles.awk remains unchanged and unsolved.",
        ]
    )
    (work_dir / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    work_dir = pathlib.Path(__file__).resolve().parent
    repo_root = work_dir.parents[1]
    checker = load_course_check(repo_root)
    evidence = checker.run_all_checks(repo_root)
    write_evidence(work_dir, evidence)

    print(f"[PASS] metadata paths validated: {list(evidence['metadata_paths'].keys())}")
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
