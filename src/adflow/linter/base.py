from __future__ import annotations

import enum
from dataclasses import dataclass


class Severity(enum.Enum):
    """Lint finding severity levels.

    - error: would get the ad rejected, violate FTC, or burn money against budget policy.
    - warning: likely to underperform, off-spec, or risky but allowed.
    - info: stylistic / educational.
    """

    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


@dataclass(frozen=True)
class LintFinding:
    """A single lint finding."""

    rule_code: str
    severity: Severity
    message: str
    path: str = ""

    def format_short(self) -> str:
        """One-line summary: [SEVERITY] rule_code: message (at path)."""
        location = f" (at {self.path})" if self.path else ""
        return f"[{self.severity.value.upper()}] {self.rule_code}: {self.message}{location}"

    def format_rich(self) -> str:
        """Rich-formatted string for CLI output."""
        color_map = {
            Severity.ERROR: "red",
            Severity.WARNING: "yellow",
            Severity.INFO: "blue",
        }
        color = color_map[self.severity]
        location = f" (at {self.path})" if self.path else ""
        return (
            f"[bold {color}]{self.severity.value.upper()}[/bold {color}] "
            f"{self.rule_code}: {self.message}{location}"
        )


def format_findings(findings: list[LintFinding]) -> str:
    """Format a list of findings as a human-readable report."""
    if not findings:
        return "No lint findings."

    lines: list[str] = []
    errors = [f for f in findings if f.severity == Severity.ERROR]
    warnings = [f for f in findings if f.severity == Severity.WARNING]
    infos = [f for f in findings if f.severity == Severity.INFO]

    for finding in findings:
        lines.append(finding.format_short())

    lines.append("")
    lines.append(
        f"Summary: {len(errors)} error(s), {len(warnings)} warning(s), {len(infos)} info(s)"
    )
    return "\n".join(lines)


def has_blocking_errors(
    findings: list[LintFinding], *, allow_warnings: bool = False
) -> bool:
    """Return True if findings contain issues that should block launch."""
    for f in findings:
        if f.severity == Severity.ERROR:
            return True
        if f.severity == Severity.WARNING and not allow_warnings:
            return True
    return False
