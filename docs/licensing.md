# Licences of JARVIS OS and what it uses

*Checked 3 December 2026 against the installed package metadata, and against the model cards
and READMEs named below. This is a summary for a household running JARVIS for itself, not
legal advice. Check again before redistributing anything, and before any commercial use.*

## The short version

- **JARVIS OS** is MIT-licensed (see `LICENSE`).
- **For personal use at home, everything it installs by default is fine.**
- **The default British voice and the wake-word model are not licensed for commercial use.**
  Don't sell or rent out a JARVIS that uses them, and don't use them in a business.
- **The optional local AI model** (`--local-ai`) and the software that runs it are all openly
  licensed (Apache-2.0 model, MIT engine), including for commercial use.
- **Piper is GPL-3.0-or-later.** That matters only if you redistribute JARVIS bundled with
  Piper, for example by publishing a Docker image.

## Speech models (downloaded at install time, not stored in the repository)

| Model | Used for | Licence | Notes |
|---|---|---|---|
| Piper voice `en_GB-alan-medium` | Speaking (default voice) | **All rights reserved, not licensed for commercial use** (model card: dataset "Copyright 2022 Mycroft AI, All Rights Reserved") | Downloaded from `rhasspy/piper-voices` at a pinned commit by `scripts/fetch_models.py`. Other voices have their own model cards; read the one for any voice you switch to. |
| openWakeWord `hey_jarvis` | Wake word | **CC BY-NC-SA 4.0** (non-commercial, share-alike) | Per the openWakeWord README, all its pre-trained models use this licence. A custom model you train yourself (`<data>/models/oww/<name>.onnx`) has whatever licence its training data allows. |
| openWakeWord feature models (melspectrogram, embedding) | Wake word | Embedding model provided by Google under Apache-2.0, per the openWakeWord README | Bundled in openwakeword 0.4, downloaded for 0.5+. |
| Silero VAD | End-of-speech detection | MIT | Comes with openWakeWord. |
| Whisper `base.en` (CTranslate2 conversion, `Systran/faster-whisper-base.en`) | Speech recognition | MIT | Downloaded on first use or by `fetch_models.py`. |

Because the default voice and wake word are non-commercial, the defaults are right for a home
assistant and wrong for a product sold to others. A commercial use would need a voice with a
permissive model card and a wake-word model trained on suitably licensed data.

## Local AI model (optional, downloaded by `fetch_models.py --local-ai`)

| Model | Licence | Source (pinned commit and SHA-256 in `scripts/fetch_models.py`) |
|---|---|---|
| **SmolLM3-3B**, Q4_K_M GGUF (default) | Apache-2.0 | `ggml-org/SmolLM3-3B-GGUF`, a quantised copy of `HuggingFaceTB/SmolLM3-3B` |
| SmolLM2-1.7B-Instruct, Q4_K_M GGUF | Apache-2.0 | `HuggingFaceTB/SmolLM2-1.7B-Instruct-GGUF` |
| Qwen3.5-2B, Q4_K_M GGUF | Apache-2.0 | `unsloth/Qwen3.5-2B-GGUF`, a quantised copy of `Qwen/Qwen3.5-2B` |
| Qwen3.5-0.8B, Q8_0 GGUF | Apache-2.0 | `ggml-org/Qwen3.5-0.8B-GGUF` |

The licences are as declared on each Hugging Face repository (licence tag and model card),
checked on 4 December 2026. No Llama or Gemma model is offered: their licences are their
makers' own terms, not open-source licences, and the owner chose not to use them. If you put a
different GGUF file in `<data>/models/llm/`, its licence is yours to check.

## Software JARVIS depends on

Licences as declared by the installed packages (`importlib.metadata`):

| Package | Licence |
|---|---|
| fastapi, pydantic, PyYAML, faster-whisper, ctranslate2, onnxruntime | MIT |
| uvicorn, starlette, httpx2, psutil, websockets, av | BSD-3-Clause |
| anthropic (Claude SDK), tzdata, huggingface-hub, tokenizers | Apache-2.0 |
| openwakeword (code) | Apache-2.0 |
| cryptography | Apache-2.0 OR BSD-3-Clause |
| numpy | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 |
| zeroconf | LGPL-2.1-or-later (used as an unmodified library) |
| **piper-tts** | **GPL-3.0-or-later** |
| vosk (optional) | Apache-2.0 |
| sounddevice (optional, device agent) | MIT |
| llama-cpp-python and the llama.cpp it builds (optional, local AI) | MIT |
| diskcache (optional, local AI) | Apache-2.0 |
| jinja2, MarkupSafe (optional, local AI) | BSD-3-Clause |

**Piper and the GPL.** JARVIS imports Piper only when Piper is the selected speech engine
(`backend/jarvis/voice/providers/local.py`). Piper is an optional extra (`voice-local`), not a
core dependency. Installing it on your own computer doesn't affect your rights. If you
**distribute** a package or image that includes Piper together with JARVIS, follow the GPL for
that distribution: provide the corresponding source and keep the licence notices. The MIT
licence of JARVIS's own code is compatible with that. To avoid the question, distribute without
the `voice-local` extra (`--build-arg VOICE=`) and let users install it themselves, or use a
Wyoming speech server.

**FFmpeg** is installed from Debian as a separate program and run as a subprocess to decode
music streams. JARVIS doesn't link against it.

**Control Centre** (built into `backend/jarvis/static/`): React and React DOM (MIT); the build
tools (Vite, TypeScript) aren't shipped.

## Online services

JARVIS calls these only when a request needs them. None needs an account unless stated.

| Service | Terms that matter |
|---|---|
| **Anthropic Claude API** | Needs the owner's own API key and is billed to the owner. Anthropic's commercial terms and usage policies apply. JARVIS sends only what a request needs. See the [security and privacy review](reports/security-privacy-review.md). |
| **Open-Meteo** (weather) | Free API for non-commercial use. Data CC BY 4.0, so attribution is required. JARVIS shows "Weather data by Open-Meteo.com (CC BY 4.0)" with weather answers in the Control Centre and the terminal. |
| **Wikipedia** (look-ups) | Text CC BY-SA 4.0. JARVIS names the source when it reads a summary. When the local AI model uses a summary as reference material, the answer is the model's own words and the Control Centre shows which article it read. |
| **DuckDuckGo** Instant Answer API | JARVIS names the source it reports. |
| **RSS news feeds** | Headlines and short summaries are read aloud with the source named, for personal use. JARVIS doesn't store or republish articles. |
| **Radio Browser** | Community directory of station streams. Each station's own terms apply to its stream. |
| **Spotify** | Needs the owner's own Spotify developer app and account. Playback control needs Premium. JARVIS controls Spotify Connect players through the official Web API. It never records or re-streams Spotify audio. |
| **Home Assistant, calendars, email** | The owner's own services and accounts, connected with the owner's credentials or OAuth. |

## Echo Dot foundation (not part of JARVIS)

emOS and EchoMuse are MIT-licensed (busybox GPL-2.0, wpa_supplicant BSD), per their
repositories. JARVIS doesn't include or redistribute any of their code. It implements the
documented wire protocol on its own side. See [`docs/deployment/echo-dot-2.md`](deployment/echo-dot-2.md).
