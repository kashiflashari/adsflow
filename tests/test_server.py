from __future__ import annotations

from pathlib import Path

import pytest

import adflow.server as server_module
from adflow.server import (
    _generate_confirm_token,
    _make_result,
    _verify_confirm_token,
)


@pytest.fixture(autouse=True)
def _clear_used_tokens() -> None:
    """Clear the used tokens set before each test to avoid cross-test contamination."""
    server_module._used_tokens.clear()


class TestMakeResult:
    def test_standard_shape(self) -> None:
        result = _make_result("Test summary")
        assert result["summary"] == "Test summary"
        assert result["warnings"] == []
        assert result["errors"] == []

    def test_with_errors(self) -> None:
        result = _make_result("Failed", errors=["err1", "err2"])
        assert len(result["errors"]) == 2

    def test_extra_fields(self) -> None:
        result = _make_result("OK", plan_hash="abc123")
        assert result["plan_hash"] == "abc123"


class TestConfirmationTokens:
    def test_generate_and_verify(self) -> None:
        token = _generate_confirm_token("hash_gen_verify", "launch")
        assert _verify_confirm_token(token, "hash_gen_verify", "launch")

    def test_single_use(self) -> None:
        token = _generate_confirm_token("hash_single_use", "launch")
        # First use succeeds
        assert _verify_confirm_token(token, "hash_single_use", "launch")
        # Second use fails (single-use)
        assert not _verify_confirm_token(token, "hash_single_use", "launch")

    def test_wrong_plan_hash(self) -> None:
        token = _generate_confirm_token("hash_correct", "launch")
        assert not _verify_confirm_token(token, "wrong_hash", "launch")

    def test_wrong_action(self) -> None:
        token = _generate_confirm_token("hash_action_test", "launch")
        assert not _verify_confirm_token(token, "hash_action_test", "rollback")

    def test_invalid_token_format(self) -> None:
        assert not _verify_confirm_token("not-a-valid-token", "hash", "launch")

    def test_tampered_signature(self) -> None:
        token = _generate_confirm_token("hash_tamper", "launch")
        # Tamper with the signature
        parts = token.rsplit(":", 1)
        tampered = parts[0] + ":0000000000"
        assert not _verify_confirm_token(tampered, "hash_tamper", "launch")


class TestMCPTools:
    @pytest.mark.asyncio
    async def test_validate_plan_tool(self) -> None:
        from adflow.server import validate_plan

        result = await validate_plan("nonexistent.yml")
        assert "errors" in result
        assert len(result["errors"]) > 0

    @pytest.mark.asyncio
    async def test_list_launches_tool(self, tmp_path: Path) -> None:
        from adflow.server import list_launches

        result = await list_launches(str(tmp_path))
        assert "summary" in result
