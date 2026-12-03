# ADR-0005: Deterministic local intent parser before any model call

- Status: Accepted
## Decision
A rule-based British-English parser (`backend/jarvis/nlu/`) recognises timers, alarms,
reminders, time/date, volume, playback, weather, news, lights, routines, model switching,
conversation commands, tasks and training commands. Only unmatched requests go to Claude.
## Why
Works offline, costs nothing, is predictable for safety-relevant actions, and keeps Level-1
latency in milliseconds.
