# Speech engine selection (Phase 0)

## Candidates

| Engine | Type | Licence | British English | Custom vocabulary | Notes |
|---|---|---|---|---|---|
| **faster-whisper** (CTranslate2) | ASR | MIT | Yes (English models are accent-robust) | `initial_prompt` / `hotwords` biasing | int8 CPU inference; models from Hugging Face (Systran) |
| whisper.cpp | ASR | MIT | Yes | `--prompt` | C++; good for ARM; would run via a Wyoming server |
| Vosk (Kaldi) | ASR | Apache-2.0 | `vosk-model-en-gb` exists (older) | Runtime grammar restriction | Very light, lower accuracy on open dictation |
| OpenAI Whisper (PyTorch) | ASR | MIT | Yes | prompt | Too heavy for a home server CPU |
| **Piper** (`piper-tts`, OHF-Voice/piper1-gpl) | TTS | **GPL-3.0-or-later** | Several en_GB voices (alan, alba, northern_english_male, southern_english_female, …) | n/a | Fast VITS/ONNX; each voice carries its own dataset licence |
| eSpeak NG | TTS | GPL-3.0 | Yes (robotic) | Pronunciation rules | Emergency fallback only |
| **openWakeWord** | Wake word | Code Apache-2.0; pre-trained models **CC BY-NC-SA 4.0** | n/a | Custom models trainable from synthetic speech | Ships `hey_jarvis_v0.1` |
| microWakeWord | Wake word | Apache-2.0 | n/a | ESPHome models incl. a community "Jarvis" | Used on-device by TECHO5 |
| Silero VAD | VAD | MIT | n/a | n/a | ONNX, bundled with openWakeWord |

## Measured feasibility (this development container, 3 Dec 2026)

**Conditions:** x86-64 cloud container, 4 vCPU, no GPU. Input speech was **synthesised by
Piper (`en_GB-alan-medium`)**, not recorded from a human, so accuracy here says nothing
about real accents, room noise or far-field microphones. None of this ran on an Echo Dot.

| Test | Result |
|---|---|
| Piper `en_GB-alan-medium` load | 0.39–0.46 s |
| Piper synthesis | 0.04–0.08 s for 1.2–2.5 s of audio (≈30× faster than real time) |
| openWakeWord `hey_jarvis` on "Hey Jarvis." | max score 0.998 |
| openWakeWord `hey_jarvis` on "Jarvis." (no "hey") | max score 0.997 |
| openWakeWord on "What's the weather tomorrow?" / "Hello there, how are you?" | 0.000 / 0.000 |
| openWakeWord processing time | 0.07–0.14 s for 3.2–4.5 s of audio |
| faster-whisper `tiny.en` int8 | 0.36–0.37 s per 1.6–3.0 s utterance; 3/3 transcripts correct (numbers come back as digits: "10 minutes") |
| faster-whisper `base.en` int8 | 0.51–0.55 s per utterance; 3/3 correct |

The full reproducible benchmark is `scripts/benchmark_voice.py`; its latest output is in
[`docs/reports/benchmark-report.md`](../reports/benchmark-report.md).

## Decision

- **ASR:** faster-whisper, default model `base.en` (int8) on the JARVIS host; `tiny.en` for
  slow hosts; `small.en` when accuracy matters more than latency. Replaceable by any Wyoming
  ASR server (e.g. whisper.cpp) through the provider system. Vosk is available as a provider
  for very low-power hosts.
- **TTS:** Piper with a British voice (`en_GB-alan-medium`, male RP-style, as default).
  Because Piper is GPL-3.0, JARVIS (MIT) talks to it **through the provider interface**:
  in-process only when the owner installs the optional `voice-local` extra, otherwise through
  a separate `wyoming-piper` process. No real person's voice is cloned.
- **Wake word:** openWakeWord with the stock `hey_jarvis` model, which in testing also fires
  on a bare "Jarvis". A dedicated "jarvis" model can be trained with openWakeWord's
  synthetic-data tooling or EchoMuse's `oww_forge` and dropped into `models/wakeword/`.
  The stock models are licensed non-commercial (CC BY-NC-SA 4.0), which suits a personal
  home device but must be revisited for any commercial use.
- **VAD:** energy-based VAD with adaptive noise floor (no dependencies); Silero VAD when
  `onnxruntime` is installed.
