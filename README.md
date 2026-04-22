# adflow

**Declarative ad-launch engine.** Write a YAML plan describing campaigns, ad sets, ads, and creatives. `adflow` validates it, lints it (static + AI-backed policy checks), dry-runs it, launches it to an ad platform as **paused** entities, and supports one-command rollback via a manifest.

v0.1.0 supports **Meta (Facebook)** only. The platform interface is multi-platform from day one.

Available as a CLI (`adflow`) and an MCP server (`adflow.server`).

---

## Safety Model

`adflow` is designed around the principle that **accidental ad spend is catastrophic and unrecoverable**:

- **Paused by default.** Every entity created on any ad platform ships with `status: PAUSED`. There is no code path that creates an active entity.
- **Dry-run is the default.** Any command that would hit a real ad platform requires explicit `--yes` (CLI) or a `confirm_token` round-trip (MCP).
- **No manifest, no launch.** Every successful launch writes a `manifest.json` before returning success.
- **Budget policy is re-checked at launch time**, not just at parse time.
- **Linter errors block launch.** Warnings block unless `--allow-warnings` is passed.
- **Zero secrets in logs.** Access tokens are redacted before any logging.
- **Every HTTP call has a 30s timeout and retry with exponential backoff.**

---

## Quickstart

```bash
# Install
uv sync

# Configure credentials
cp .env.example .env
# Edit .env with your META_ACCESS_TOKEN and ANTHROPIC_API_KEY

# Validate a plan
uv run adflow validate examples/plan.example.yml

# Lint (static rules only, skip AI policy lint)
uv run adflow lint examples/plan.example.yml --no-policy-lint

# Lint (with AI policy check — requires ANTHROPIC_API_KEY)
uv run adflow lint examples/plan.example.yml

# Dry-run (preview what would be created)
uv run adflow dry-run examples/plan.example.yml --no-policy-lint

# Launch (real API call — creates PAUSED entities)
uv run adflow launch examples/plan.example.yml --yes

# Check status
uv run adflow status launches/<dir>/manifest.json

# Rollback (pause all entities)
uv run adflow rollback launches/<dir>/manifest.json

# List all launches
uv run adflow list-launches
```

---

## CLI Reference

| Command | Description |
|---|---|
| `adflow validate <plan.yml>` | Validate plan schema and cross-references |
| `adflow lint <plan.yml>` | Run static + policy lint |
| `adflow dry-run <plan.yml>` | Preview what would be created |
| `adflow launch <plan.yml> --yes` | Launch to platform (creates PAUSED entities) |
| `adflow rollback <manifest.json>` | Pause all entities from a launch |
| `adflow status <manifest.json>` | Query current entity statuses |
| `adflow list-launches` | List all launches |
| `adflow version` | Print version |

### Common flags

- `--no-policy-lint` — Skip the AI-backed policy lint (saves API calls)
- `--allow-warnings` — Don't let warnings block launch
- `--verbose` / `-v` — Enable debug logging

---

## MCP Server

Run the MCP server for integration with Claude Desktop or other MCP clients:

```bash
uv run python -m adflow.server
```

### MCP Tools

| Tool | Description | Destructive? |
|---|---|---|
| `validate_plan` | Validate a plan YAML | No |
| `lint_plan` | Static + policy lint | No |
| `dry_run` | Preview what would be created | No |
| `launch_plan` | Launch to platform | Yes (requires confirm_token) |
| `rollback_launch` | Pause all entities from a launch | Yes (requires confirm_token) |
| `get_status` | Query entity statuses | No |
| `list_launches` | List all launches | No |

Destructive tools use a **confirmation-token pattern**: the first call returns a token; the second call with that token executes. This ensures a human sees the plan before execution.

### Claude Desktop Config

See `examples/claude_desktop_config.json` for a drop-in config snippet.

---

## Plan YAML Schema

```yaml
plan_name: q1-acquisition          # Unique plan name
platform: meta                     # Platform (only "meta" in v0.1.0)
account_id: act_123456789          # Ad account ID

budget_policy:
  daily_cap: 500.00                # Max daily spend across all ad sets
  lifetime_cap: 15000.00           # Max lifetime spend (optional)
  currency: USD

campaigns:
  - name: "Q1 Acquisition - Cold"
    objective: conversions         # conversions | traffic | awareness | engagement | leads | app_promotion
    adsets:
      - name: "US 25-54 Interest"
        daily_budget: 50.00
        targeting:
          age_min: 25
          age_max: 54
          geos: ["US"]
          interests: ["fitness", "health"]
        ads:
          - name: "Hero Image v1"
            creative_ref: hero_v1  # References a key in creatives

creatives:
  hero_v1:
    type: image                    # Only "image" in v0.1.0
    image_path: assets/hero.png    # Relative to plan file
    primary_text: "Your ad copy here"
    headline: "Headline"
    description: "Description"
    call_to_action: LEARN_MORE     # LEARN_MORE | SHOP_NOW | SIGN_UP | etc.
    url: "https://example.com/landing?utm_source={{platform}}"
```

Jinja2 templates in URLs are rendered at load time with `{{platform}}`, `{{plan_name}}`, and `{{campaign_name}}` variables.

---

## Lint Rules

### Static Rules

| Rule Code | Severity | Description |
|---|---|---|
| `URL_NO_SCHEME` | error | URL missing http/https scheme |
| `URL_BAD_SCHEME` | error | URL uses unsupported scheme |
| `URL_NO_HOST` | error | URL missing host |
| `URL_MISSING_UTM` | warning | URL missing utm_source parameter |
| `TEXT_PRIMARY_TOO_LONG` | warning | Primary text exceeds 125 chars |
| `TEXT_HEADLINE_TOO_LONG` | warning | Headline exceeds 40 chars |
| `TEXT_DESCRIPTION_TOO_LONG` | warning | Description exceeds 30 chars |
| `IMAGE_NOT_FOUND` | error | Image file doesn't exist |
| `IMAGE_BAD_FORMAT` | error | Unsupported image format |
| `IMAGE_TOO_SMALL` | error | Image below 600x600 minimum |
| `IMAGE_BELOW_RECOMMENDED` | info | Image below 1200x628 recommended |
| `IMAGE_UNREADABLE` | error | Image file can't be read |
| `BUDGET_CAP_EXCEEDED` | error | Daily spend exceeds budget cap |
| `BUDGET_TOO_LOW` | warning | Daily budget below $1 |
| `TARGETING_TOO_BROAD` | warning | All ages, no interests |
| `TARGETING_NARROW_AGE` | info | Age range < 5 years |
| `TARGETING_BAD_GEO` | error | Invalid 2-letter geo code |
| `CREATIVE_BAD_CTA` | error | Invalid call-to-action value |

### Policy Rules (AI-backed)

| Rule Code | Severity | Description |
|---|---|---|
| `META_PERSONAL_ATTRIBUTES` | error | Asserts personal attributes about viewer |
| `META_MISLEADING_CLAIMS` | error | Unrealistic promises or "miracle" language |
| `META_DISCRIMINATORY` | error | Discriminatory targeting implications |
| `META_PROFANITY` | error | Profanity or vulgar language |
| `META_SENSATIONAL` | warning | Sensationalist or clickbait language |
| `META_BEFORE_AFTER` | error | Before/after transformation claims |
| `FTC_TESTIMONIAL_DISCLOSURE` | warning | Missing "results may vary" disclosure |
| `FTC_MATERIAL_CONNECTION` | warning | Undisclosed material connection |
| `FTC_SUBSTANTIATION` | warning | Unsubstantiated claims |

---

## Credential Setup

### Meta

1. Go to [Meta for Developers](https://developers.facebook.com/)
2. Create an app with Marketing API access
3. Generate an access token with `ads_management` and `ads_read` permissions
4. Set `META_ACCESS_TOKEN` in your `.env` file

### Anthropic (for policy lint)

1. Get an API key from [Anthropic Console](https://console.anthropic.com/)
2. Set `ANTHROPIC_API_KEY` in your `.env` file

---

## Development

```bash
# Run all tests
uv run pytest

# Run with coverage
uv run pytest --cov=adflow --cov-report=term-missing

# Run subset
uv run pytest -k linter
uv run pytest -m "not network"

# Smoke test
uv run python scripts/smoke_test.py
```

---

## Architecture

```
src/adflow/
  cli.py          — Typer CLI (thin wrapper, delegates to modules)
  server.py       — FastMCP server with confirmation-token pattern
  spec.py         — Pydantic v2 models (Plan, Campaign, AdSet, Ad, Creative)
  loader.py       — YAML → Plan with Jinja2 templating
  validator.py    — Cross-reference and semantic validation
  budget_policy.py — Budget cap evaluation (pure functions)
  launcher.py     — Orchestration pipeline (load → validate → lint → launch → manifest)
  manifest.py     — Versioned manifest read/write with atomic writes
  rollback.py     — Reverse-order entity pausing
  status.py       — Entity status queries
  errors.py       — Exception hierarchy + redact()
  linter/
    base.py       — LintFinding, Severity, formatters
    static.py     — Deterministic lint rules
    policy.py     — AI-backed policy lint (Anthropic)
    prompts.py    — Versioned system prompt
  platforms/
    base.py       — AbstractAdapter interface
    meta.py       — Meta (Facebook) Graph API implementation
```

Platform-specific code lives **only** in `platforms/<name>.py`. The rest of the codebase is platform-agnostic.

---

## License

Proprietary. All rights reserved.
