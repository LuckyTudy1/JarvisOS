# ADR-0006: Control Centre — React 18 + TypeScript + Vite, served by jarvisd

- Status: Accepted
## Decision
A single-page app built to static files and served by the backend at `/`. It uses only the
public REST API and the `/api/v1/events` WebSocket, so the CLI and dashboard share logic.
No CSS framework (hand-written CSS variables, dark theme, cyan accents) to keep the bundle
small. The browser terminal calls the same restricted interpreter as `jarvis` CLI.
