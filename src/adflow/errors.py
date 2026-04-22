from __future__ import annotations

import re


class AdflowError(Exception):
    """Base exception for all adflow errors."""


class ValidationError(AdflowError):
    """Plan failed cross-reference or semantic validation."""


class LintError(AdflowError):
    """Linting produced blocking errors."""


class LaunchError(AdflowError):
    """Launch pipeline failed."""


class RollbackError(AdflowError):
    """Rollback operation failed."""


class ManifestError(AdflowError):
    """Manifest read/write/integrity failure."""


class PlatformError(AdflowError):
    """Platform API call failed."""


class BudgetPolicyError(AdflowError):
    """Budget policy violation detected."""


# Patterns that indicate sensitive values in strings
_REDACT_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # access_token=XXXXX in URLs or bodies
    (re.compile(r"(access_token=)[^\s&\"']+", re.IGNORECASE), r"\1[REDACTED]"),
    # Bearer tokens in headers
    (re.compile(r"(Bearer\s+)[^\s\"']+", re.IGNORECASE), r"\1[REDACTED]"),
    # Authorization header values
    (re.compile(r"(Authorization:\s*)[^\s\"']+", re.IGNORECASE), r"\1[REDACTED]"),
    # Common secret/token/key assignments (key=value, key: value)
    (
        re.compile(
            r"((?:token|secret|key|password|api_key|apikey|access_token|"
            r"META_ACCESS_TOKEN|ANTHROPIC_API_KEY)\s*[=:]\s*)[^\s,;\"'}\]]+",
            re.IGNORECASE,
        ),
        r"\1[REDACTED]",
    ),
]


def redact(value: str) -> str:
    """Strip tokens, secrets, and API keys from a string before logging.

    This function MUST be called before any print/log/repr that might
    contain credentials. See CLAUDE.md §0.7.
    """
    result = value
    for pattern, replacement in _REDACT_PATTERNS:
        result = pattern.sub(replacement, result)
    return result
