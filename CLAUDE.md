# CLAUDE.md — adflow

> Persistent context for Claude Code sessions in this repo.
> If anything below conflicts with a user instruction in chat, **surface the conflict before acting** — do not silently override.

---

## 0. Read this first (load-bearing invariants)

These are non-negotiable. If a change would violate one, stop and ask the human.

1. **Paused-by-default.** Every entity created on any ad platform ships with `status: PAUSED`. There is **no code path** in this repo that creates an active entity. `grep -ri 'status.*ACTIVE' src/` should return zero hits for *created* entities. Activation is a separate, explicit command (not in v0.1.0).
2. **Dry-run is the default.** Any command that would hit a real ad platform requires an explicit `--launch` (CLI) or a `confirm_token` round-trip (MCP). Accidental launches are catastrophic and unrecoverable in spend.
3. **No manifest, no launch.** Every successful launch writes `launches/<ISO8601>-<plan-name>/manifest.json` *before* returning success. Manifests are the only source of truth for rollback — never read entity state back from a platform to discover what we created.
4. **Manifests are append-only.** Never edit a past manifest. Rollback writes a *new* `rolled-back-<ISO8601>.json` next to the original.
5. **Linter errors block launch.** Warnings block unless the caller passes `--allow-warnings` / `allow_warnings=true`.
6. **Budget policy is re-checked at launch time**, not just at parse time. The plan can be valid at lint and invalid at launch (file edits, time-based caps).
7. **Zero secrets in logs.** Access tokens, page tokens, and pixel access tokens are redacted by `adflow.errors.redact()` *before* any `print`, `log`, `repr`, or exception bubbles up. Tests assert this.
8. **Every external HTTP call has a 30s timeout and one retry on 429/5xx with exponential backoff.** No exceptions, no bare `httpx.get`.
9. **Platform-specific code lives only in `src/adflow/platforms/<name>.py`.** Nothing in `launcher.py`, `linter/`, `cli.py`, `server.py`, etc. may import from a specific platform module or know that "Meta" exists. The abstraction is the product.
10. **MCP destructive tools validate paths.** `launch`, `rollback`, anything that reads or writes a manifest must reject paths outside `./launches/`. No `..`, no symlinks out, no absolute paths to elsewhere.

If you find yourself wanting to relax any of these "just for this case" — that is the signal to stop and ask.

---

## 1. What adflow is (one paragraph)

`adflow` is a declarative ad-launch engine. A user writes a YAML plan describing campaigns, adsets, ads, creatives, and budget policy. `adflow` validates the plan, lints it (static + LLM-backed policy lint), dry-runs it, launches it to an ad platform as **paused** entities, and supports one-command rollback via a manifest. v0.1.0 ships Meta only; the platform interface is multi-platform from day one. Available as a CLI (`adflow`) and an MCP server (`adflow.server`).

For the *why* and the marketing pitch, see `README.md`. This file is for working *in* the codebase.

---

## 2. Quick reference

```bash
# setup
uv sync                               # install deps
cp .env.example .env                  # then fill in META_ACCESS_TOKEN, ANTHROPIC_API_KEY

# everyday loop
uv run adflow validate examples/plan.example.yml
uv run adflow lint     examples/plan.example.yml [--no-policy-lint]
uv run adflow dry-run  examples/plan.example.yml
uv run adflow launch   examples/plan.example.yml --yes        # real API call, paused entities
uv run adflow rollback launches/2026-01-15T14-22-00-q1-acquisition-lipid-stack/manifest.json
uv run adflow status   launches/.../manifest.json
uv run adflow list-launches

# MCP server (stdio)
uv run python -m adflow.server

# tests
uv run pytest                         # all
uv run pytest -k linter               # subset
uv run pytest --cov=adflow --cov-report=term-missing
uv run pytest -m "not network"        # skip the few tests that hit example.com

# smoke
uv run python scripts/smoke_test.py   # validate+lint+dry-run on both example plans

# safety greps (run before tagging a release)
grep -rEi "status.*['\"]ACTIVE['\"]" src/      # must be empty
grep -rEi "(token|secret|key)\s*=" src/ | grep -v redact   # no leaks
```

---

## 3. Repo map

```
src/adflow/
  __init__.py            # __version__
  cli.py                 # Typer entrypoint. Thin — delegates to launcher/linter/etc.
  server.py              # FastMCP server. Confirmation-token pattern lives here.
  spec.py                # Pydantic v2 models for the Plan schema. Single source of truth.
  loader.py              # YAML → Plan, UTM Jinja2 templating. No I/O beyond reading files.
  validator.py           # Cross-reference + semantic checks (NOT static linter rules).
  budget_policy.py       # Cap evaluation. Pure functions. Used by validator AND launcher.
  errors.py              # Exception types + redact(). Import redact() everywhere logs touch tokens.
  linter/
    base.py              # LintFinding, Severity (error|warning|info), formatters.
    static.py            # Deterministic rules. Pure. No network, no LLM.
    policy.py            # LLM-backed. One call per ad. Anthropic tool-use for structured JSON.
    prompts.py           # System prompt for the policy linter. Versioned constant.
  platforms/
    base.py              # AbstractAdapter. Add a method here BEFORE any platform-specific impl.
    meta.py              # Only impl in v0.1.0. Graph API v21.0 via httpx.
  launcher.py            # Orchestrates: load → validate → lint → policy recheck → upload → create → manifest.
  manifest.py            # Read/write. Strict versioned schema. Append-only discipline enforced here.
  rollback.py            # Reverse-order pause. Resilient to partial failures.
  status.py              # Reads a manifest, queries platform for current state, returns table.

examples/
  plan.example.yml             # Realistic, lints clean.
  plan.policy-violation.yml    # Intentionally bad — must produce ≥1 lint ERROR.
  assets/                      # Sample creatives used by the example plans.
  claude_desktop_config.json   # Drop-in MCP config snippet.
  demo_prompts.md              # 6 prompts that exercise the MCP surface end-to-end.

launches/                # Runtime output. Gitignored except .gitkeep.
tests/
  fixtures/plans/        # YAML fixtures (clean + every failure mode).
  fixtures/meta/         # Captured Graph API responses (IDs scrubbed).
  fixtures/creatives/    # Tiny PNGs/JPGs for image-dimension tests.
  test_*.py              # One file per src module + test_end_to_end.py.
scripts/smoke_test.py
```

When adding a file, the rule of thumb: if it's platform-specific, it goes in `platforms/`. If it's a new lint rule, it's a function in `linter/static.py` (or a new prompt section in `prompts.py`). Almost nothing needs a new top-level module.

---

## 4. The platform abstraction (read before touching `platforms/`)

`platforms/base.py` defines `AbstractAdapter`. This is the *only* surface the rest of the codebase sees. Every method on it must be:

- **Async** (`async def`).
- **Returning platform-agnostic types** — IDs are `str`, statuses are an `EntityStatus` enum defined in `base.py`, never platform-native objects.
- **Idempotent where possible** — uploads should hash and dedupe, pause should be safe to call on already-paused entities.

When you add a method to `AbstractAdapter`:
1. Add it to `base.py` first with a docstring describing the contract.
2. Implement it in `meta.py`.
3. Add `NotImplementedError` stubs in any other adapter that exists (none in v0.1.0).
4. Add a test in `test_<platform>_adapter.py` that mocks the HTTP layer with `respx`.

Things that must **never** appear outside `platforms/meta.py`:
- The strings `"facebook"`, `"meta"`, `"graph.facebook.com"` (except in tests, config, and docs).
- Imports of Meta-specific exception classes.
- Hardcoded Graph API endpoint paths.
- Knowledge of Meta's specific objective enum names (`OUTCOME_SALES`, etc.) — translation lives in the adapter.

If the next platform (TikTok, Google) would need a different shape, **add the shape to `base.py`** before specializing — don't bolt it onto a Meta-specific path.

---

## 5. Conventions

### Code style
- Python 3.11+, type hints everywhere, `from __future__ import annotations` at the top of every module.
- `pydantic` v2 for all data models. Use `model_config = ConfigDict(frozen=True)` for anything that flows into a manifest.
- Async-first for any I/O. Sync wrappers (for the CLI) live in `cli.py` only and use `asyncio.run`.
- Errors: raise typed exceptions from `adflow.errors`. Never raise bare `Exception` or `RuntimeError`. The CLI catches `AdflowError` and prints a friendly message; everything else is a bug and should crash.
- `httpx.AsyncClient` is constructed once per launch run and passed down — never instantiated per-call.
- No `print()` outside `cli.py` and `server.py`'s top-level handlers. Use the logger; the logger redacts tokens.

### Logging
- Use `logging.getLogger("adflow.<module>")`.
- Before logging *anything* that might contain a token or a request body, route it through `adflow.errors.redact(value)`.
- HTTP request logging logs method + URL + status only by default. Bodies are gated behind `ADFLOW_LOG_BODIES=1` and still redacted.

### Testing
- `pytest` + `pytest-asyncio` (mode = `auto`).
- Mock HTTP with `respx`. Real network calls in tests are a bug — mark the rare exception with `@pytest.mark.network` and exclude from CI default.
- Mock the LLM in `test_linter_policy.py` by stubbing the Anthropic client. Never call the real API in tests.
- Every new lint rule needs a passing fixture *and* a failing fixture in `tests/fixtures/plans/`.
- Coverage targets (enforced in CI): `validator.py`, `linter/static.py`, `launcher.py`, `manifest.py` ≥ 80%.

### MCP
- Every tool returns a structured result with `summary: str`, `warnings: list`, `errors: list`. Even on success.
- Destructive tools (`launch`, `rollback`) use the **confirmation-token pattern**:
  - First call returns `{"requires_confirmation": true, "confirm_token": "<opaque>", "reason": "..."}`.
  - Token is HMAC-signed with a process-lifetime secret; payload encodes the plan hash + action + expiry (5 min).
  - Second call with the token executes. Token is single-use.
- This means an LLM physically cannot launch a high-budget plan in one tool call — there's always a human-visible confirm step in the transcript.
- `manifest_path` arguments are validated to be inside `./launches/` (resolved, no traversal). Reject otherwise with a clear error.

### Manifests
- Schema is versioned (`"version": "1"`). Bump on any breaking change.
- Write atomically: write to `manifest.json.tmp`, then `os.replace()`. A crashed launch should never leave a half-written manifest.
- `plan_hash` is `sha256` of the **canonical JSON** of the parsed Plan (sort keys, no whitespace). Used to detect plan drift between lint and launch.
- Never mutate. Rollback writes a sibling file. Status writes nothing.

---

## 6. Adding a new lint rule

1. Decide static vs policy:
   - **Static** if it's deterministic, fast, and doesn't need world knowledge (URL parses, image is big enough, budget math sums).
   - **Policy (LLM)** if it needs judgement about copy or imagery against ad policies.
2. Static rules: add a function `check_<thing>(plan: Plan) -> list[LintFinding]` in `linter/static.py` and call it from `run_static_lint`. Pure, no I/O except file existence checks.
3. Policy rules: extend the system prompt in `linter/prompts.py`. Add 1–2 examples (input copy + expected finding). Bump the prompt version constant.
4. Add `LintFinding.rule_code` constants like `META_PERSONAL_ATTRIBUTES`, `FTC_TESTIMONIAL_DISCLOSURE`. Document them in `README.md` under the lint-rules table.
5. Add fixture pair to `tests/fixtures/plans/` and tests to `test_linter_static.py` or `test_linter_policy.py`.

Severity guidance:
- `error` — would get the ad rejected by the platform, would violate FTC, or would burn money against budget policy.
- `warning` — likely to underperform, off-spec, or risky but allowed.
- `info` — stylistic / educational.

---

## 7. Adding a new platform (v0.2 work — sketch only)

1. Add `src/adflow/platforms/<name>.py` implementing `AbstractAdapter`.
2. Extend `Plan.platform` literal in `spec.py` to include the new name.
3. Add fixtures under `tests/fixtures/<name>/` with scrubbed real responses.
4. Add a section in `README.md` documenting credential setup.
5. **Do not** touch `launcher.py`, `cli.py`, or `server.py` to add platform-specific logic. If you need to, the abstraction is wrong — fix `base.py` instead.

---

## 8. Out of scope (refuse politely; do not implement)

If a user asks for any of these, surface that it's out of scope for v0.1.0 and confirm before proceeding:

- TikTok adapter, Google Ads adapter (planned v0.2)
- Video, carousel, collection, dynamic creatives (v0.2 — single image only today)
- `adflow activate` command (v0.2)
- Archive-mode rollback (v0.2 — pause-only today)
- Per-ad A/B variant generators (v0.3)
- Plan synthesis from briefs — `adflow` consumes plans, doesn't author them
- Credential vault, OAuth flow, web UI, multi-tenancy
- Automated budget pacing or bid adjustments post-launch
- Removing or weakening any of the §0 invariants

---

## 9. Ask the human before

These are explicit triggers to stop and confirm, not to push through:

- **Any change to paused-by-default behavior**, no matter how it's framed.
- **Any change that lets `--launch` be implicit**, including "smart defaults" like detecting test accounts.
- **Switching off the policy linter by default** in any code path.
- **Adding a dependency** that isn't in the original tech stack (`fastmcp`, `typer`, `httpx`, `pydantic`, `pyyaml`, `anthropic`, `rich`, `pillow`, `pytest`, `pytest-asyncio`, `respx`, `jinja2`).
- **Calling the Meta Graph API from anywhere other than `platforms/meta.py`.**
- **A Meta API flow not described in the README** (e.g. an ad-validation pre-check endpoint). Surface it, propose handling, then code.
- **Bumping the Graph API version.** The current pinned version and reason are in `platforms/meta.py` at the top.
- **Editing a past manifest file**, ever, for any reason.
- **Adding a code path that logs request bodies without redaction.**
- **Loosening MCP path validation** for `launches/`.

---

## 10. Definition of done (any change)

Before opening a PR or claiming a task is complete:

- [ ] Tests pass: `uv run pytest`
- [ ] Coverage thresholds hold for the four core modules
- [ ] `uv run python scripts/smoke_test.py` passes (validates both example plans behave as labeled)
- [ ] `grep -rEi "status.*['\"]ACTIVE['\"]" src/` returns no created-entity hits
- [ ] No new direct platform imports outside `platforms/`
- [ ] No new unredacted token paths (manual review of any new logging)
- [ ] If user-visible behavior changed: README quickstart still accurate
- [ ] If the Plan schema changed: `examples/plan.example.yml` and all fixtures updated, manifest version bumped if breaking
- [ ] If a new lint rule: paired pass/fail fixtures + `rule_code` documented in README
- [ ] If a new MCP tool: returns the standard `{summary, warnings, errors}` shape and uses confirmation tokens if destructive

---

## 11. External references (verify before relying on them)

These change. **Fetch fresh** before writing or modifying related code — do not rely on memory.

- Meta ad policies (used by the policy linter prompt): https://transparency.meta.com/policies/ad-standards/
- Meta Marketing API docs (Graph API endpoints): https://developers.facebook.com/docs/marketing-api
- Meta Marketing API changelog (for version bumps): https://developers.facebook.com/docs/graph-api/changelog
- FTC Endorsement Guides (used by the policy linter prompt): https://www.ftc.gov/business-guidance/resources/ftc-endorsement-guides-what-people-are-asking
- Anthropic tool use (structured output for the policy linter): https://docs.claude.com/en/docs/build-with-claude/tool-use
- FastMCP / Anthropic MCP Python SDK: https://github.com/jlowin/fastmcp

When you fetch any of these, note the date in a comment at the call site so the next session knows when it was last verified.

---

## 12. Anti-patterns (things AI agents commonly do wrong here)

- ❌ "I'll just add a `--force` flag" → No. If a check exists, it's load-bearing. Ask first.
- ❌ Logging the full HTTP response object — it contains the access token in headers. Always redact.
- ❌ Reading entity state back from Meta to "rebuild" a manifest. The manifest *is* the truth. If it's lost, the launch is unrecoverable by design.
- ❌ Catching `Exception` to "make it more robust." Let unknown errors crash; they're bugs.
- ❌ Adding a Meta-specific field to `Plan` in `spec.py`. Platform-specific config goes in a `platform_overrides` dict that the adapter interprets.
- ❌ Calling the LLM more than once per ad in the policy linter. Cost discipline is a feature.
- ❌ Generating a plan from a brief because "the user seemed to want it." That's v0.3. Refuse and confirm.
- ❌ Using `requests` instead of `httpx`. Async-first, one HTTP library, no exceptions.
- ❌ Writing tests that hit `graph.facebook.com`. Mock with `respx`, always.

---

*Last updated when bumping `adflow.__version__`. If you change an invariant in §0, also bump the major version and update the README's safety model section.*
