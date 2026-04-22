from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from adflow.cli import app

runner = CliRunner()

EXAMPLES_DIR = Path(__file__).parent.parent / "examples"


class TestValidateCommand:
    def test_validate_clean_plan(self) -> None:
        result = runner.invoke(app, ["validate", str(EXAMPLES_DIR / "plan.example.yml")])
        assert result.exit_code == 0
        assert "valid" in result.output.lower()

    def test_validate_nonexistent(self) -> None:
        result = runner.invoke(app, ["validate", "nonexistent.yml"])
        assert result.exit_code == 1

    def test_validate_bad_budget(self) -> None:
        bad_plan = Path(__file__).parent / "fixtures" / "plans" / "bad_budget.yml"
        if bad_plan.exists():
            result = runner.invoke(app, ["validate", str(bad_plan)])
            assert result.exit_code == 1


class TestLintCommand:
    def test_lint_clean_plan(self) -> None:
        result = runner.invoke(
            app, ["lint", str(EXAMPLES_DIR / "plan.example.yml"), "--no-policy-lint"]
        )
        assert result.exit_code == 0

    def test_lint_nonexistent(self) -> None:
        result = runner.invoke(app, ["lint", "nonexistent.yml", "--no-policy-lint"])
        assert result.exit_code == 1


class TestDryRunCommand:
    def test_dry_run_clean(self) -> None:
        result = runner.invoke(
            app,
            ["dry-run", str(EXAMPLES_DIR / "plan.example.yml"), "--no-policy-lint"],
        )
        assert result.exit_code == 0
        assert "would create" in result.output.lower() or "campaign" in result.output.lower()


class TestLaunchCommand:
    def test_launch_requires_yes(self) -> None:
        result = runner.invoke(
            app, ["launch", str(EXAMPLES_DIR / "plan.example.yml")]
        )
        assert result.exit_code == 1
        assert "confirm" in result.output.lower() or "--yes" in result.output


class TestVersionCommand:
    def test_version(self) -> None:
        result = runner.invoke(app, ["version"])
        assert result.exit_code == 0
        assert "0.1.0" in result.output


class TestListLaunchesCommand:
    def test_list_no_launches(self, tmp_path: Path) -> None:
        result = runner.invoke(app, ["list-launches", "--launches-dir", str(tmp_path)])
        assert result.exit_code == 0
