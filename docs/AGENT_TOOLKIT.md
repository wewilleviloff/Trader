# Trader v2 agent toolkit

This repository includes workspace-level customizations for GitHub Copilot in VS Code.

## Skills

- trader-v2-codebase-audit — read-only audit of legacy code and file-by-file migration plan.
- bybit-v5-demo-api — Bybit V5 Demo REST/WebSocket integrations.
- trend-pullback-strategy — pure closed-candle 15M/5M/1M strategy logic.
- risk-engine-decimal — exact sizing, fees, margin, portfolio risk, and kill switch.
- bybit-order-execution-safety — idempotent order submission, partial fills, protection, and closes.
- position-recovery-trade-accounting — lifecycle, reconciliation, SQLite migration, and actual PnL.
- fastapi-react-dashboard — preserve and integrate the existing FastAPI/React Dashboard.
- trader-v2-qa-demo-release — focused tests, static checks, and authorized Demo release checks.

Invoke a skill from Copilot Chat with its slash command, for example /trader-v2-codebase-audit.

## Custom agents

- trader-v2-architect — plan, shared contracts, integration, and task routing.
- bybit-integration-engineer — Bybit V5 REST/WebSocket and execution adapter.
- quant-engineer — indicators, strategy, execution-cost math, and risk algorithms.
- dashboard-engineer — FastAPI contracts and the existing React UI.
- qa-security-reviewer — independent audit, test quality, and safety review.

## Hooks

The repository-level hooks are configured in .github/hooks/trader-lifecycle.json:

- sessionStart: injects repository and Demo-safety context.
- preToolUse: blocks a conservative set of clearly unsafe actions (Live mode, secret-file access, destructive Git/database commands).
- postToolUse: performs cheap Python syntax checks on edited Python files and reminds the agent of frontend checks.
- agentStop: checks diff whitespace and syntax of changed Python files before the agent finishes.

Hooks run only in a trusted workspace with a Copilot-compatible harness and can be disabled by local/organization policy. VS Code currently labels Agent Hooks as Preview. They are guardrails, not a substitute for application-level Live-mode isolation, GitHub permissions, review, or operating-system security.

## Local verification

From the repository root:

    python -m unittest discover -s .github/hooks -p "test_*.py" -v
    python -m compileall -q .github/hooks

The hooks require only Python's standard library. Commands are configured for Windows PowerShell and POSIX shells.

The hook tests do not connect to Bybit, read .env, make HTTP requests, or place orders.

## First-time setup in VS Code

1. Open the Trader repository as a trusted workspace.
2. Select the Copilot harness/session target.
3. Start a new Copilot session so workspace Skills are discovered.
4. Open Chat: Open Customizations and check Skills, Agents, and Hooks.
5. Confirm the four workspace hooks are enabled. If your organization manages hooks or disables preview hooks, follow its policy.
6. Run the local verification commands above.
7. Try /trader-v2-codebase-audit first. It is intentionally read-only and should produce an inventory and migration matrix, not code edits.

Do not run a Demo order test as part of setup. Such a test must be explicitly requested and must use Demo credentials only.
