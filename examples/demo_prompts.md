# adflow MCP Demo Prompts

These prompts exercise the full MCP tool surface. Run them in order for a complete demo.

## 1. Validate a clean plan

> Validate the plan at `examples/plan.example.yml`. Tell me if it's valid.

## 2. Lint a clean plan (static only)

> Lint the plan at `examples/plan.example.yml` with policy lint skipped. Show me the results.

## 3. Dry-run a clean plan

> Do a dry-run of `examples/plan.example.yml` (skip policy lint). Show me what would be created.

## 4. Validate a bad plan

> Validate the plan at `examples/plan.policy-violation.yml`. What errors does it have?

## 5. Lint a bad plan (should fail)

> Lint `examples/plan.policy-violation.yml` (skip policy lint). I expect errors — show them all.

## 6. List launches

> List all launches. Are there any?
