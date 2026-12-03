# Benchmark report

Every figure here was measured by `scripts/benchmark.py`. Nothing is estimated, extrapolated or
copied from another project. The raw results are in [`benchmarks/`](benchmarks/).

> **Only one machine has been measured: the development container.** It is a 4-core x86_64
> virtual machine, not a Raspberry Pi and not an Echo Dot. Don't read these numbers as Pi or
> Echo performance. ARM cores are slower, and memory there is much tighter. When someone
> measures real hardware, add a section below with that machine's name. See
> [the hardware acceptance checklist](../testing/hardware-acceptance-checklist.md), items A11
> and B21.

## Machine

| | Development container (3 December 2026) |
|---|---|
| CPU | Intel Xeon Processor @ 2.10 GHz, 4 cores (virtualised) |
| Memory | 16 GB |
| OS | Linux 6.18 (x86_64), inside Docker |
| Python | 3.13.18 |
| Engines | faster-whisper 1.2.1 (CTranslate2 4.9.1), piper-tts 1.8.0, openwakeword 0.4.0, onnxruntime 1.32.0 |

Run it yourself:

```bash
.venv/bin/python scripts/benchmark.py --json results.json
```

## Results

Two complete runs, one with each Whisper model. Times are medians, with the 95th percentile in
brackets.

### Local request handling (no Claude, no internet)

| Measurement | Result |
|---|---|
| Intent parser, per utterance (17 phrases × 200 rounds) | 0.065 ms (0.141 ms) |
| HTTP `POST /assistant/ask`, built-in requests, end to end on loopback (100 requests) | 3.0–3.3 ms (4.1–4.9 ms) |
| …of which handled by a local intent | 100 of 100 |
| HTTP `GET /health` (100 requests) | 1.3–1.7 ms (1.6–2.5 ms) |

The ask figure covers parsing, the skill (time, date, timers) and the HTTP round trip. It
doesn't include speech.

### Speech engines

The test phrases are the 12 from the voice-training set, synthesised by Piper and fed straight to
Whisper. **This is clean synthetic speech, not a microphone in a room.**

| Engine | base.en run | tiny.en run |
|---|---|---|
| Piper `en_GB-alan-medium`: load + first sentence | 460 ms | 472 ms |
| Piper synthesis per phrase (avg 2.9 s of audio) | 103 ms (121 ms) | 95 ms (115 ms) |
| Piper real-time factor | 0.036 | 0.033 |
| Whisper load (int8) | 843 ms | 910 ms |
| Whisper recognition per phrase | **562 ms** (591 ms) | **337 ms** (383 ms) |
| Whisper real-time factor | 0.194 | 0.118 |
| Whisper mean word error rate (12 phrases) | 4.4% | 6.9% |
| openWakeWord `hey_jarvis` per 80 ms frame | 2.5 ms (3.3 ms) | 2.2 ms (2.7 ms) |
| …share of one core while listening | 3.2% | 2.9% |
| …synthetic "Hey Jarvis" detected | 5 of 5 | 5 of 5 |
| Silero VAD per 30 ms frame | 0.31 ms (0.43 ms) | 0.17 ms (0.28 ms) |

The word error rate varies between runs, because Piper adds a little randomness to each
synthesis. Earlier base.en runs on the same machine measured 3.1% and 4.4%; an earlier tiny.en
run measured 8.3%.

### jarvisd as a service

Started as a real process on a fresh data directory, with no network services.

| Measurement | No speech engines | With engines, base.en | With engines, tiny.en |
|---|---|---|---|
| Start to healthy | 1.6–1.7 s | 2.7 s | 2.7 s |
| Speech engines ready | — | 2.8 s | 2.9 s |
| Resident memory, idle | **140 MB** | **677 MB** | **590 MB** |
| Resident memory after 200 requests | 141 MB | 677 MB | 591 MB |
| SIGTERM to exit | 0.16 s | 0.22 s | 0.22 s |

## What this does and doesn't tell you

- **Memory is the constraint for small computers.** With the local speech engines loaded, jarvisd
  used 590–680 MB on this machine. That points to 2 GB or more for a Raspberry Pi running
  everything locally, and explains why the Echo Dot (512 MB, shared with its own audio pipeline)
  isn't asked to run the speech engines. The installer warns below 1.8 GB. **These are x86_64
  figures. ARM memory use hasn't been measured.**
- **The wake word is cheap enough to run continuously.** About 3% of one core per audio stream
  here. More devices means more streams on the host.
- **Speech recognition dominates response time.** About 0.56 s (base.en) or 0.34 s (tiny.en) for
  a 3-second request here. A Pi 4 will be slower by an unmeasured factor. Measure it with the
  checklist, item A11.
- **Not measured yet:** any ARM machine, the Echo Dot, a real microphone, recognition in noise,
  false wakes per hour, Claude round-trip latency (no API key was used in development), music
  streaming CPU, and many devices at once.
- **Synthetic speech is easier than real speech.** Real-room word error rates will be higher.

## Earlier one-off measurements (same machine)

- `voice test` loop-back in jarvisd: ASR 573–580 ms, TTS 126 ms for a 2.8 s phrase, WER 0%. Run
  in the Docker image (Python 3.12, openwakeword 0.4) and in a Debian 12 install (Python 3.11,
  openwakeword 0.6).
- `docker stop` on the container: about 1 s.
- Docker image with the local speech engines: 1.87 GB.
