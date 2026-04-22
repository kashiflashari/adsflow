"""Smoke test: validate + lint + dry-run on both example plans.

The clean plan should pass validation and static lint.
The violation plan should fail validation (budget cap exceeded).
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

# Ensure the src directory is on the path
src_dir = Path(__file__).parent.parent / "src"
sys.path.insert(0, str(src_dir))

from adflow.linter.base import Severity, has_blocking_errors
from adflow.linter.static import run_static_lint
from adflow.loader import load_plan
from adflow.validator import validate_plan


def test_clean_plan() -> None:
    """The example plan should validate and lint cleanly."""
    plan_path = Path(__file__).parent.parent / "examples" / "plan.example.yml"
    print(f"\n=== Testing clean plan: {plan_path.name} ===")

    # Load
    plan = load_plan(plan_path)
    print(f"  Loaded plan: {plan.plan_name}")

    # Validate
    errors = validate_plan(plan)
    if errors:
        print(f"  FAIL: Validation errors: {errors}")
        sys.exit(1)
    print("  Validation: PASS")

    # Static lint
    findings = run_static_lint(plan)
    lint_errors = [f for f in findings if f.severity == Severity.ERROR]
    if lint_errors:
        print(f"  FAIL: Lint errors:")
        for f in lint_errors:
            print(f"    - {f.format_short()}")
        sys.exit(1)
    print(f"  Static lint: PASS ({len(findings)} finding(s), 0 errors)")


def test_violation_plan() -> None:
    """The violation plan should produce at least 1 error."""
    plan_path = Path(__file__).parent.parent / "examples" / "plan.policy-violation.yml"
    print(f"\n=== Testing violation plan: {plan_path.name} ===")

    # Load
    plan = load_plan(plan_path)
    print(f"  Loaded plan: {plan.plan_name}")

    # Validate — should have errors (budget cap exceeded + unreferenced creative)
    errors = validate_plan(plan)
    if not errors:
        print("  FAIL: Expected validation errors but got none")
        sys.exit(1)
    print(f"  Validation correctly found {len(errors)} error(s):")
    for err in errors:
        print(f"    - {err}")

    # Static lint — should have errors
    findings = run_static_lint(plan)
    lint_errors = [f for f in findings if f.severity == Severity.ERROR]
    if not lint_errors:
        print("  FAIL: Expected lint errors but got none")
        sys.exit(1)
    print(f"  Static lint correctly found {len(lint_errors)} error(s):")
    for f in lint_errors:
        print(f"    - {f.format_short()}")


def main() -> None:
    print("adflow smoke test")
    print("=" * 40)
    test_clean_plan()
    test_violation_plan()
    print("\n" + "=" * 40)
    print("All smoke tests PASSED")


if __name__ == "__main__":
    main()
