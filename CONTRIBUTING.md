# Contributing to JARVIS OS

How to set up a development copy, run the checks, find your way around the code, and make a change that fits. Start with the [architecture](docs/architecture.md); it explains each component and how they talk to each other.

## Setting up

You need Linux or macOS, Python 3.11 or newer, ffmpeg, and [ruff](https://docs.astral.sh/ruff/) for linting. To work on the Control Centre you also need Node 20 or newer, and Playwright with its Chromium for the browser test: `npm install -g playwright`, `npx playwright install chromium`, and `export NODE_PATH="$(npm root -g)"` so the test can find it.

```bash
python3 -m venv .venv
```

```bash
.venv/bin/pip install -e ".[voice-local,dev]"
```

Download the speech models into `./var`, the data folder used below (about 200 MB: the Piper voice and Whisper `base.en`, hash-checked). Leave this out if you don't need real speech; the tests that need the models skip without them.

```bash
.venv/bin/python scripts/fetch_models.py --data-dir ./var
```

Run JARVIS from the checkout, with its data in `./var` (ignored by git):

```bash
.venv/bin/jarvisd --data-dir ./var
```

Open http://127.0.0.1:8780 and create an owner account. For a microphone and speaker on the same computer, also install the `device-audio` extra and run `.venv/bin/jarvis-device`. Without a microphone, use the simulated device on the Devices page.

## Checks

Run all of these before you commit.

```bash
.venv/bin/python -m pytest -q
```

```bash
ruff check .
```

If you changed the Control Centre, rebuild it, type-check it and run the browser test:

```bash
bash scripts/build_frontend.sh --test
```

Occasionally, and before a release:

```bash
.venv/bin/python -m pytest -q -m network
```

```bash
scripts/security_check.sh
```

```bash
.venv/bin/python scripts/benchmark.py --json results.json
```

The network tests use live public services and can fail when one of them rate-limits you. The security check installs bandit and pip-audit in a throwaway environment, never in `.venv`.

## Where things live

| Folder | What |
|---|---|
| `backend/jarvis/` | `jarvisd`: the API (`api/`), assistant and skills (`assistant.py`, `skills/`), intent parser (`nlu/`), Claude (`ai/`), voice (`voice/`), devices and the Echo Link (`devices/`), integrations, routines (`automations/`), plugins, updates, security |
| `backend/jarvis/static/` | The built Control Centre. It is committed, so installs don't need Node. Rebuild it with `scripts/build_frontend.sh`; don't edit it by hand. |
| `backend/jarvis_launcher/` | `jarvis-launch`: picks the release to run, and rolls back a failing one |
| `frontend/` | The Control Centre source (React, TypeScript, Vite) and its browser test (`e2e/smoke.mjs`) |
| `device/agent/` | `jarvis-device`, the microphone and speaker agent |
| `companion/` | The desktop companion that opens apps on a paired computer |
| `cli/` | The `jarvis` command |
| `plugin-sdk/`, `plugins/` | The plugin SDK and the bundled example plugin |
| `config/` | The Claude model registry and the update-signing key folder |
| `deploy/` | The installer, systemd units and the Docker image |
| `scripts/` | Model download, frontend build, benchmarks, security checks, release packaging |
| `tests/` | The test suite. `fakes.py` holds the test doubles. |
| `docs/` | Everything else. [PROGRESS.md](PROGRESS.md) says where development stands. |

## Common changes

| To… | Do this |
|---|---|
| Add a Claude model | Usually nothing: `models discover` in the terminal finds new models from Anthropic's Models API, and `latest:<family>` aliases follow them. To pin one, add it to `config/models.yaml`. |
| Add a voice command | Add a rule to `backend/jarvis/nlu/parser.py` with a namespaced intent (`area.action`), a function decorated with `@skill("area.action")` in `backend/jarvis/skills/`, and tests with the phrasings people actually use (`tests/test_nlu.py`, `tests/test_assistant.py`) |
| Add an integration | Follow an existing one, such as `integrations/weather.py`: a service class with a `status()` method, an error class whose message JARVIS can speak, the shared HTTP helpers in `integrations/http.py` (they set timeouts and size limits), and a line in `assembly.py`. Wrap any text from outside as untrusted, and say plainly when it isn't linked. |
| Add a routine trigger or action | Extend `backend/jarvis/automations/engine.py` and the routine builder in `frontend/src/pages/Automations.tsx` |
| Add a feature someone else might not want | Write a plugin instead ([plugin guide](docs/guides/plugins.md)) |
| Support a new kind of device | Implement `devices.base.DeviceConnection`, or use the native device protocol that `jarvis-device` speaks |
| Make a significant design decision | Add a decision record in `docs/adr/` |

## Ground rules

These come from the project brief and aren't negotiable:

- **Two language models, no more.** The local AI model answers everyday questions on the JARVIS computer, and Claude is the only cloud model, for big jobs ([ADR-0008](docs/adr/0008-local-model-for-everyday-questions.md), which amends ADR-0004). Don't add other providers or services (no Ollama, Gemini, ChatGPT…). Local models must be openly licensed (Apache-2.0 or MIT, so no Llama or Gemma), pinned by commit and SHA-256 in `scripts/fetch_models.py`, and evaluated with `scripts/eval_local_ai.py` before they're offered.
- **The local model gets no tools.** It only writes text. Anything that acts (devices, calendars, email) goes through skills or Claude's permission-checked tools.
- **Never commit secrets or personal data:** no API keys, tokens, passwords, recordings, real names, addresses or email addresses, in code, tests, fixtures or docs. Tests use made-up values.
- **Sensitive actions need independent approval** (a password or PIN, never voice). The AI never gets a shell, and nothing it reads can grant a permission. New tools and plugin features need a permission and, if sensitive, an approval.
- **Never touch the Echo Dot automatically.** No unlock, flashing or exploit code. The Echo stage is the owner's decision.
- **Don't spend money for the user.** Nothing buys credits, upgrades accounts or automates a consumer website.
- **Be honest about evidence.** Don't describe a feature as working on hardware, or with a service, unless it has been tried there. Mark simulated and test-double results as such.
- **Keep updates painless.** Settings and data must survive an update. Database changes go in `backend/jarvis/db_migrations.py` as a new migration. A breaking change needs a migration path and an entry under *Breaking changes* in [CHANGELOG.md](CHANGELOG.md).

## Style

- **Python:** 3.11+, type hints, `ruff` clean (configuration in `pyproject.toml`). Async for anything that waits on the network or audio.
- **TypeScript:** strict mode, no new dependencies without a good reason.
- **Tests:** every feature and every bug fix gets a test. Use the doubles in `tests/fakes.py`, not real services.
- **Words:** British English, plain language, and messages a person can act on. JARVIS's spoken replies are short. The docs are written for someone who knows some coding but isn't an embedded-systems expert.

## Releases

1. Update the version in `pyproject.toml` and `backend/jarvis/__init__.py`, and add the release to [CHANGELOG.md](CHANGELOG.md).
2. Run every check above.
3. Build and sign the package with the release key, which never goes in the repository:

```bash
.venv/bin/python scripts/release.py build --version 0.2.0 --key ~/jarvis-signing/jarvis-release.key --out dist/
```

```bash
.venv/bin/python scripts/release.py index dist/
```

4. Publish `dist/` where installations look for updates (`updates.source`). See [updating JARVIS](docs/guides/updates.md).
