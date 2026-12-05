---
name: trader-v2-codebase-audit
description: Read-only audit of the existing Trader repository before Trader v2 work. Use when asked to inspect architecture, map legacy behavior, compare implementation with the v2 baseline, identify risks, or prepare a file-by-file migration plan.
argument-hint: "[audit scope or target module]"
---

# Trader v2 codebase audit

## Mission

Produce an evidence-based read-only assessment of the repository. Do not edit files, create commits, run trading operations, or contact Bybit during this skill.

The target requirements are in docs/TRADER_V2_BASELINE.md. The existing Python bot is a legacy implementation and must not be mistaken for Trader v2.

## Procedure

1. Confirm repository root, current branch, working-tree status, Python version, dependency manifests, Dashboard package scripts, and top-level layout. Do not inspect .env or secret values.
2. Read README.md, pyproject.toml, requirements.txt, dashboard/package.json, and docs relevant to the requested scope.
3. Trace runtime flow from bybit_bot/main.py through scanner, strategy, risk_manager, order_manager, position_manager, trade_journal, websocket_client, and web_server. Follow callers and data structures; do not infer behavior from filenames.
4. Inspect Dashboard API usage and state management when frontend work is in scope.
5. Compare evidence with every applicable section of docs/TRADER_V2_BASELINE.md.
6. Separate findings into:
   - already present and reusable;
   - partially present but needs modification;
   - missing;
   - unsafe or conflicting legacy behavior;
   - specification ambiguity requiring owner decision.
7. For each finding, cite exact repository paths and relevant functions/classes. Distinguish observed facts from recommendations.
8. Build a dependency-aware implementation order. Identify shared contracts that must be agreed before parallel work, especially config, models, state, errors, and persistence.
9. Include an acceptance checklist and the smallest focused test set for each workstream.

## Required output

Return:
- executive assessment;
- actual architecture and runtime call graph;
- module-by-module matrix: current behavior, v2 target, required action, dependencies, risk;
- API and Dashboard contract inventory;
- persistence and recovery findings;
- security / Live-mode exposure findings;
- unresolved spec questions;
- sequenced migration plan with safe parallel boundaries.

## Safety rules

- Read-only. No source edits, database writes, order calls, API-key reads, or deployment.
- Do not run the bot to “see what happens”.
- Do not assume old README or old design docs override the v2 baseline.
- Do not label unverified behavior as a confirmed defect. Inspect the actual implementation and callers.
