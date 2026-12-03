# ADR-0003: Backend stack — Python 3.11+, FastAPI, SQLite, asyncio

- Status: Accepted
## Decision
Python because every chosen voice component (faster-whisper, openWakeWord, Piper, Wyoming,
Vosk) is Python-native, and the Anthropic SDK is first-class in Python. FastAPI/Starlette for
REST + WebSocket; SQLite (WAL) via the standard library for zero-administration storage;
PyYAML for configuration; `cryptography` (Fernet) for secrets.
## Rejected
Go/Rust backend — would need FFI or sidecar processes for the voice stack with no measured
benefit at single-household scale. Node backend — weaker local speech ecosystem.
