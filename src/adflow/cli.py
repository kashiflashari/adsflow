from __future__ import annotations

import asyncio
import logging
import os
import sys
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from adflow import __version__
from adflow.errors import AdflowError, redact

app = typer.Typer(
    name="adflow",
    help="Declarative ad-launch engine. Write YAML, launch paused campaigns.",
    no_args_is_help=True,
)
console = Console()
error_console = Console(stderr=True)


def _setup_logging(verbose: bool = False) -> None:
    """Configure logging with redaction."""
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(levelname)s %(name)s: %(message)s",
    )


def _get_access_token() -> str:
    """Get Meta access token from environment."""
    token = os.environ.get("META_ACCESS_TOKEN", "")
    if not token:
        error_console.print("[red]META_ACCESS_TOKEN not set in environment[/red]")
        raise typer.Exit(1)
    return token


@app.command()
def validate(
    plan_path: str = typer.Argument(..., help="Path to the plan YAML file"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """Validate a plan file (schema + cross-references)."""
    _setup_logging(verbose)
    try:
        from adflow.loader import load_plan
        from adflow.validator import validate_plan

        plan = load_plan(plan_path)
        errors = validate_plan(plan)

        if errors:
            error_console.print(f"[red]Validation failed with {len(errors)} error(s):[/red]")
            for err in errors:
                error_console.print(f"  - {err}")
            raise typer.Exit(1)

        console.print(f"[green]Plan {plan.plan_name!r} is valid.[/green]")

    except AdflowError as exc:
        error_console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1)


@app.command()
def lint(
    plan_path: str = typer.Argument(..., help="Path to the plan YAML file"),
    no_policy_lint: bool = typer.Option(False, "--no-policy-lint", help="Skip LLM policy lint"),
    allow_warnings: bool = typer.Option(False, "--allow-warnings"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """Lint a plan file (static rules + optional LLM policy check)."""
    _setup_logging(verbose)
    try:
        from adflow.linter.base import Severity, format_findings, has_blocking_errors
        from adflow.linter.static import run_static_lint
        from adflow.loader import load_plan
        from adflow.validator import validate_or_raise

        plan = load_plan(plan_path)
        validate_or_raise(plan)

        findings = run_static_lint(plan)

        if not no_policy_lint:
            try:
                import anthropic

                from adflow.linter.policy import run_policy_lint

                client = anthropic.AsyncAnthropic()
                policy_findings = asyncio.run(run_policy_lint(plan, client))
                findings.extend(policy_findings)
            except Exception as exc:
                console.print(f"[yellow]Policy lint skipped: {redact(str(exc))}[/yellow]")

        report = format_findings(findings)
        console.print(report)

        if has_blocking_errors(findings, allow_warnings=allow_warnings):
            raise typer.Exit(1)

        console.print("[green]Lint passed.[/green]")

    except AdflowError as exc:
        error_console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1)


@app.command(name="dry-run")
def dry_run_cmd(
    plan_path: str = typer.Argument(..., help="Path to the plan YAML file"),
    no_policy_lint: bool = typer.Option(False, "--no-policy-lint", help="Skip LLM policy lint"),
    allow_warnings: bool = typer.Option(False, "--allow-warnings"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """Dry-run: validate, lint, and preview what would be created."""
    _setup_logging(verbose)
    try:
        from adflow.launcher import dry_run

        result = asyncio.run(
            dry_run(
                plan_path,
                allow_warnings=allow_warnings,
                skip_policy_lint=no_policy_lint,
            )
        )

        if result.errors:
            error_console.print("[red]Dry run blocked:[/red]")
            for err in result.errors:
                error_console.print(f"  - {err}")
            raise typer.Exit(1)

        if result.warnings:
            for w in result.warnings:
                console.print(f"[yellow]{w}[/yellow]")

        console.print(f"\n[bold]{result.summary}[/bold]")

        # Show campaign details
        for campaign in result.campaigns:
            console.print(f"\n  Campaign: {campaign['name']} ({campaign['objective']})")
            for adset in campaign.get("adsets", []):
                console.print(
                    f"    Adset: {adset['name']} "
                    f"(${adset['daily_budget']:.2f}/day, "
                    f"{adset['targeting']['geos']})"
                )
                for ad_name in adset.get("ads", []):
                    console.print(f"      Ad: {ad_name}")

        console.print(f"\nPlan hash: {result.plan_hash}")

    except AdflowError as exc:
        error_console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1)


@app.command()
def launch(
    plan_path: str = typer.Argument(..., help="Path to the plan YAML file"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Confirm launch (required)"),
    no_policy_lint: bool = typer.Option(False, "--no-policy-lint"),
    allow_warnings: bool = typer.Option(False, "--allow-warnings"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """Launch a plan to the ad platform (creates PAUSED entities).

    Requires --yes to confirm. This is a real API call.
    """
    _setup_logging(verbose)

    if not yes:
        error_console.print(
            "[red]Launch requires explicit confirmation. "
            "Use --yes to confirm.[/red]\n"
            "Run 'adflow dry-run' first to preview what will be created."
        )
        raise typer.Exit(1)

    try:
        import httpx

        from adflow.launcher import launch as do_launch
        from adflow.platforms import get_adapter

        token = _get_access_token()
        async_client = httpx.AsyncClient()

        async def _run() -> None:
            adapter = get_adapter("meta", access_token=token, client=async_client)
            try:
                result = await do_launch(
                    plan_path,
                    adapter,
                    allow_warnings=allow_warnings,
                    skip_policy_lint=no_policy_lint,
                )

                if result.success:
                    console.print(f"[green]{result.summary}[/green]")
                else:
                    error_console.print(f"[red]Launch failed: {result.summary}[/red]")
                    raise typer.Exit(1)
            finally:
                await async_client.aclose()

        asyncio.run(_run())

    except AdflowError as exc:
        error_console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1)


@app.command()
def rollback(
    manifest_path: str = typer.Argument(..., help="Path to the manifest.json"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """Roll back a launch by pausing all entities."""
    _setup_logging(verbose)

    try:
        import httpx

        from adflow.manifest import validate_manifest_path
        from adflow.platforms import get_adapter
        from adflow.rollback import rollback as do_rollback

        validated_path = validate_manifest_path(manifest_path)
        token = _get_access_token()
        async_client = httpx.AsyncClient()

        async def _run() -> None:
            adapter = get_adapter("meta", access_token=token, client=async_client)
            try:
                result = await do_rollback(validated_path, adapter)
                console.print(f"[green]{result['summary']}[/green]")
                if result["errors"]:
                    for err in result["errors"]:
                        error_console.print(f"[yellow]  {err}[/yellow]")
            finally:
                await async_client.aclose()

        asyncio.run(_run())

    except AdflowError as exc:
        error_console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1)


@app.command()
def status(
    manifest_path: str = typer.Argument(..., help="Path to the manifest.json"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """Check the current status of launched entities."""
    _setup_logging(verbose)

    try:
        import httpx

        from adflow.manifest import validate_manifest_path
        from adflow.platforms import get_adapter
        from adflow.status import get_status

        validated_path = validate_manifest_path(manifest_path)
        token = _get_access_token()
        async_client = httpx.AsyncClient()

        async def _run() -> None:
            adapter = get_adapter("meta", access_token=token, client=async_client)
            try:
                result = await get_status(validated_path, adapter)

                console.print(f"\n[bold]{result.summary}[/bold]\n")

                table = Table()
                table.add_column("Type")
                table.add_column("ID")
                table.add_column("Name")
                table.add_column("Status")

                for entity in result.entities:
                    table.add_row(
                        entity.entity_type,
                        entity.platform_id,
                        entity.name,
                        entity.status,
                    )

                console.print(table)
            finally:
                await async_client.aclose()

        asyncio.run(_run())

    except AdflowError as exc:
        error_console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1)


@app.command(name="list-launches")
def list_launches(
    launches_dir: str = typer.Option("launches", help="Launches directory"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """List all launches."""
    _setup_logging(verbose)

    launches_path = Path(launches_dir)
    if not launches_path.exists():
        console.print("No launches directory found.")
        return

    manifests = sorted(launches_path.glob("*/manifest.json"))
    if not manifests:
        console.print("No launches found.")
        return

    table = Table()
    table.add_column("Launch Directory")
    table.add_column("Plan Name")
    table.add_column("Launched At")
    table.add_column("Entities")

    import json

    for manifest_path in manifests:
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            table.add_row(
                manifest_path.parent.name,
                data.get("plan_name", "?"),
                data.get("launched_at", "?"),
                str(len(data.get("entities", []))),
            )
        except Exception:
            table.add_row(manifest_path.parent.name, "?", "?", "?")

    console.print(table)


@app.command()
def version() -> None:
    """Print the adflow version."""
    console.print(f"adflow {__version__}")


if __name__ == "__main__":
    app()
