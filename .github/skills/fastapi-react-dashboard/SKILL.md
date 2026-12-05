---
name: fastapi-react-dashboard
description: Modify or integrate Trader v2's FastAPI API and existing React 19 Dashboard. Use for API contracts, shared state, WebSockets, authentication, controls, charts, health panels, and TypeScript/Vite build issues.
argument-hint: "[API endpoint, Dashboard component, state contract, or UI issue]"
---

# FastAPI and React Dashboard

## Mission

Preserve the existing Dashboard and connect it to one authoritative backend state. Do not rebuild the UI from scratch or move trading decisions into the frontend.

## Existing stack observed in the repository

- Backend: FastAPI, Uvicorn, Python.
- Frontend: React 19, TypeScript, Vite 7, Tailwind CSS 4, Zustand 5.
- Existing frontend scripts: npm run lint and npm run build.
- Existing Python lint configuration: Ruff, Python 3.12 target, 120-character line length.

Verify the current manifests before changing dependencies.

## Backend contracts

The v2 API surface in the specification includes:
- GET /api/health
- GET /api/state
- GET /api/positions
- GET /api/trades
- GET /api/risk
- GET /api/signals
- GET /api/settings
- POST /api/trading/enable
- POST /api/trading/pause
- POST /api/trading/emergency-stop
- POST /api/positions/{symbol}/close
- POST /api/settings
- WS /ws

Use Pydantic request/response models and one shared State Provider. Management endpoints must validate state transitions server-side. Risk-affecting settings require strict range/type checks and an audit record. Authentication is required. Do not use wildcard CORS. Bind to 127.0.0.1 by default and document any reverse-proxy deployment change.

Distinguish Engine state from Trading state. Pausing new entries must not stop position management or synchronization. Emergency Stop semantics are not fully defined in the baseline; surface the owner decision rather than choosing whether it force-closes positions.

## Frontend rules

- Keep existing components and design language.
- Reuse Zustand as the client-side representation of backend state, not as an independent source of truth.
- All financial and risk values are calculated by the backend. Render supplied values; do not calculate authoritative Equity, Net PnL, fees, drawdown, R multiple, or risk locally.
- Controls must call authenticated backend endpoints and show pending/error/confirmed states.
- Do not optimistically display a successful exchange action before the backend confirms it.
- WebSocket reconnect should resubscribe/reload a complete state snapshot to avoid gaps.
- Distinguish unavailable/stale values from zero.
- Show Demo indicator and explicit engine/trading/health states.
- Keep API and WebSocket contracts typed and versioned consistently across Python and TypeScript.

## Security

Never embed Bybit secrets in the frontend, browser bundle, source maps, localStorage, or client-visible API responses. The browser must not call Bybit directly. Do not expose management endpoints without authentication and authorization.

## Required checks

For backend changes, run focused Python checks and API tests. For frontend changes, run npm run lint and npm run build from dashboard. Check type compatibility, reconnect behavior, loading/error states, and that all financial values originate from backend responses.
