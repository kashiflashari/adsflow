from __future__ import annotations

from adflow.errors import (
    AdflowError,
    BudgetPolicyError,
    LaunchError,
    LintError,
    ManifestError,
    PlatformError,
    RollbackError,
    ValidationError,
    redact,
)


class TestExceptionHierarchy:
    """All custom exceptions inherit from AdflowError."""

    def test_base_exception(self) -> None:
        exc = AdflowError("test")
        assert str(exc) == "test"
        assert isinstance(exc, Exception)

    def test_subclasses(self) -> None:
        for cls in [
            ValidationError,
            LintError,
            LaunchError,
            RollbackError,
            ManifestError,
            PlatformError,
            BudgetPolicyError,
        ]:
            exc = cls("test")
            assert isinstance(exc, AdflowError)


class TestRedact:
    """redact() must strip tokens/secrets from strings."""

    def test_access_token_in_url(self) -> None:
        url = "https://graph.facebook.com/v21.0/me?access_token=EAABsb123XYZ"
        result = redact(url)
        assert "EAABsb123XYZ" not in result
        assert "[REDACTED]" in result

    def test_bearer_token(self) -> None:
        header = "Authorization: Bearer sk-abc123def456"
        result = redact(header)
        assert "sk-abc123def456" not in result
        assert "[REDACTED]" in result

    def test_key_value_assignment(self) -> None:
        line = "META_ACCESS_TOKEN=my_secret_token_value"
        result = redact(line)
        assert "my_secret_token_value" not in result
        assert "[REDACTED]" in result

    def test_anthropic_key(self) -> None:
        line = "ANTHROPIC_API_KEY=sk-ant-api03-abc123"
        result = redact(line)
        assert "sk-ant-api03-abc123" not in result

    def test_no_false_positives(self) -> None:
        safe = "This is a normal log message about campaigns"
        assert redact(safe) == safe

    def test_multiple_tokens_in_one_string(self) -> None:
        msg = "token=secret1 access_token=secret2 Bearer secret3"
        result = redact(msg)
        assert "secret1" not in result
        assert "secret2" not in result
        assert "secret3" not in result
