# ADR-0006: Control Centre — React 18 + TypeScript + Vite, served by jarvisd

- Status: Accepted
## Decision
A single-page app built to static files and served by the backend at `/`. It uses only the
public REST API and the `/api/v1/events` WebSocket, so the CLI and dashboard share logic.
No CSS framework (hand-written CSS variables, dark theme, cyan accents) to keep the bundle
small. The browser terminal calls the same restricted interpreter as `jarvis` CLI.

## Consequences and follow-up decisions

- **The build is committed** (`backend/jarvis/static/`). A Raspberry Pi or Docker install then
  needs only Python; Node.js is needed only to change the dashboard
  (`scripts/build_frontend.sh`). The bundle is about 60 KB gzipped for the shell, with each
  page loaded on demand.
- **Sessions use an HttpOnly, SameSite=Strict cookie.** The dashboard never sees or stores a
  token, so a script injected into the page can't steal the session.
- **Only a 401 carrying `WWW-Authenticate` means "signed out".** Confirmation prompts
  (password or PIN for a sensitive change) also answer 401 when the PIN is wrong; those must
  show an error, not sign the user out.
- **One WebSocket per tab** feeds every page through a small event hub, so pages refresh on
  events instead of polling. The server side listens for the close as well as sending; without
  that, an idle connection kept uvicorn from shutting down on SIGTERM
  (`tests/test_shutdown.py`).
- **Testing:** `npm run e2e` starts a real `jarvisd` on a throwaway data directory and drives
  Chromium through first-run setup, every page, the terminal, enabling a plugin with a PIN,
  and asking a question. It fails on any page error, console error, 404 or 5xx.
