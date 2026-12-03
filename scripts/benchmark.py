#!/usr/bin/env python3
"""Measure JARVIS OS on the machine this runs on, and print only what was measured.

    python scripts/benchmark.py                       # everything available
    python scripts/benchmark.py --models var/models   # where the speech models are
    python scripts/benchmark.py --skip-voice --json results.json

What it measures:
  * machine: CPU, cores, memory, Python and engine versions (so results are never unlabelled);
  * local intent parser: time per utterance over the voice-training test phrases;
  * speech engines (if installed and downloaded): load time, Piper synthesis time and real-time
    factor, faster-whisper recognition time, real-time factor and word error rate on Piper's
    synthetic speech, openWakeWord and Silero VAD time per 80 ms frame;
  * jarvisd as a real process (temporary data directory, no network services): time to healthy,
    resident memory idle with and without the speech engines, and HTTP latency for the health
    check and for locally answered questions.

Synthetic speech is not a microphone: the recognition figures show engine speed and accuracy on
clean audio, not real-room performance. Nothing here talks to Claude, an Echo Dot or the internet.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import socket
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request
import warnings
from http.cookiejar import CookieJar
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
warnings.filterwarnings("ignore", message=".*CUDAExecutionProvider.*")  # onnxruntime probing for a GPU

# Built-in requests answered without Claude or the internet.
ASK_PHRASES = ["what time is it", "what's the date today", "set a timer for 10 minutes",
               "how long is left on my timer", "cancel my timer"]


def stats(samples_ms: list[float]) -> dict[str, float]:
    s = sorted(samples_ms)
    p95 = s[min(len(s) - 1, int(round(0.95 * (len(s) - 1))))]
    return {"n": len(s), "median_ms": round(statistics.median(s), 3), "p95_ms": round(p95, 3),
            "min_ms": round(s[0], 3), "max_ms": round(s[-1], 3)}


def machine() -> dict:
    info: dict[str, str] = {}
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            key, _, value = line.partition(":")
            info.setdefault(key.strip(), value.strip())
    except OSError:
        pass
    cpu = info.get("model name") or info.get("Hardware") or platform.processor() or platform.machine()
    board = info.get("Model")  # Raspberry Pi: "Raspberry Pi 4 Model B Rev 1.4"
    try:
        board = board or Path("/proc/device-tree/model").read_text().strip("\x00\n ") or None
    except OSError:
        pass
    mem_mb = None
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal"):
                mem_mb = int(line.split()[1]) // 1024
    except OSError:
        pass
    virt = None
    try:
        virt = subprocess.run(["systemd-detect-virt"], capture_output=True, text=True, timeout=5).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        pass
    if virt is None and Path("/.dockerenv").exists():
        virt = "docker"
    pkgs = {}
    for p in ("jarvis-os", "faster-whisper", "ctranslate2", "piper-tts", "openwakeword", "onnxruntime", "numpy"):
        try:
            pkgs[p] = version(p)
        except PackageNotFoundError:
            pass
    return {"cpu": cpu, "board": board, "arch": platform.machine(), "cores": os.cpu_count(), "memory_mb": mem_mb,
            "os": platform.platform(), "python": platform.python_version(), "virtualisation": virt,
            "packages": pkgs, "date": time.strftime("%Y-%m-%d %H:%M %Z")}


# ---------------------------------------------------------------------- local intent parser
def bench_parser(rounds: int) -> dict:
    from datetime import datetime

    from jarvis.nlu.parser import IntentParser
    from jarvis.voice.training import TEST_PHRASES

    parser = IntentParser(lambda: datetime(2026, 12, 3, 12, 0))
    phrases = [p.removeprefix("Jarvis, ") for p in TEST_PHRASES] + ASK_PHRASES
    for p in phrases:  # warm the regex caches
        parser.parse(p)
    samples = []
    for _ in range(rounds):
        for p in phrases:
            t = time.perf_counter()
            parser.parse(p)
            samples.append((time.perf_counter() - t) * 1000)
    unmatched = [p for p in phrases if parser.parse(p) is None]
    return {"phrases": len(phrases), "per_utterance": stats(samples), "unmatched": unmatched}


# ---------------------------------------------------------------------- speech engines
async def bench_voice(models: Path, whisper: str, voice: str) -> dict:
    out: dict = {}
    try:
        import numpy as np

        from jarvis.voice.providers import oww_compat
        from jarvis.voice.providers.local import FasterWhisper, OpenWakeWord, Piper
        from jarvis.voice.training import TEST_PHRASES, word_error_rate
        from jarvis.voice.vad import SileroVAD, VadSettings
    except ImportError as exc:
        return {"skipped": f"speech engines not installed ({exc})"}
    if not (models / "piper" / f"{voice}.onnx").exists():
        return {"skipped": f"no Piper voice in {models / 'piper'} (run scripts/fetch_models.py)"}

    t = time.perf_counter()
    tts = Piper(voice, models / "piper")
    await tts.synthesize("Warm up.")
    out["piper_load_and_first_ms"] = round((time.perf_counter() - t) * 1000)
    t = time.perf_counter()
    stt = FasterWhisper(whisper, "int8", models / "whisper")
    await stt.warm_up()
    out["whisper_load_ms"] = round((time.perf_counter() - t) * 1000)

    synth, recog, wers, audio_s = [], [], [], []
    for phrase in TEST_PHRASES:
        t = time.perf_counter()
        clip = await tts.synthesize(phrase)
        synth.append((time.perf_counter() - t) * 1000)
        audio_s.append(clip.seconds)
        pcm = clip.resampled(16000).pcm
        tr = await stt.transcribe(pcm)
        recog.append(tr.latency_ms)
        wers.append(word_error_rate(phrase, tr.text))
    total_audio = sum(audio_s)
    out["piper"] = {"voice": voice, "synthesis": stats(synth), "audio_seconds_total": round(total_audio, 2),
                    "real_time_factor": round(sum(synth) / 1000 / total_audio, 3)}
    out["whisper"] = {"model": whisper, "compute_type": "int8", "recognition": stats(recog),
                      "real_time_factor": round(sum(recog) / 1000 / total_audio, 3),
                      "mean_wer": round(statistics.mean(wers), 3), "phrases": len(wers)}

    frame = 1280  # 80 ms at 16 kHz
    clip = await tts.synthesize("Hey Jarvis, what's the weather like tomorrow?")
    pcm = np.frombuffer(clip.resampled(16000).pcm, dtype=np.int16)
    pcm = np.concatenate([np.zeros(16000, dtype=np.int16), pcm, np.zeros(16000, dtype=np.int16)])
    frames = [pcm[i:i + frame].tobytes() for i in range(0, len(pcm) - frame, frame)]
    try:
        t = time.perf_counter()
        wake = OpenWakeWord("hey_jarvis", threshold=0.5, min_frames=1, model_dir=models / "oww")
        out_wake = {"load_ms": round((time.perf_counter() - t) * 1000), "openwakeword": list(oww_compat.oww_version())}
        per = []
        detected = 0
        for _ in range(5):
            wake.reset()
            hits = 0
            for f in frames:
                t = time.perf_counter()
                hits += len(wake.process(f))
                per.append((time.perf_counter() - t) * 1000)
            detected += hits > 0
        out_wake["per_80ms_frame"] = stats(per)
        out_wake["share_of_one_core_pct"] = round(statistics.mean(per) / 80 * 100, 1)
        out_wake["detected"] = f"{detected}/5 passes of a synthetic 'Hey Jarvis' phrase"
        out["wake"] = out_wake
    except Exception as exc:  # noqa: BLE001
        out["wake"] = {"skipped": str(exc)}
    try:
        vad = SileroVAD(VadSettings(), models / "oww")
        per = []
        for f in frames * 5:
            arr = np.frombuffer(f, dtype=np.int16)
            for i in range(0, frame, 480):  # the VAD's own 30 ms frames
                chunk = arr[i:i + 480]
                if len(chunk) < 480:
                    break
                t = time.perf_counter()
                vad.is_speech(chunk)
                per.append((time.perf_counter() - t) * 1000)
        out["silero_vad"] = {"per_30ms_frame": stats(per), "share_of_one_core_pct": round(statistics.mean(per) / 30 * 100, 1)}
    except Exception as exc:  # noqa: BLE001
        out["silero_vad"] = {"skipped": str(exc)}
    return out


# ---------------------------------------------------------------------- jarvisd as a process
def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _rss_mb(pid: int) -> float | None:
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("VmRSS"):
                return round(int(line.split()[1]) / 1024, 1)
    except OSError:
        return None
    return None


def bench_process(voice: bool, models: Path, requests: int, whisper: str = "base.en") -> dict:
    data = Path(tempfile.mkdtemp(prefix="jarvis-bench-"))
    if voice:  # reuse the downloaded models instead of fetching them again
        (data / "models").symlink_to(models.resolve(), target_is_directory=True)
    port = _free_port()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ANTHROPIC_", "JARVIS"))}
    env.update({"JARVIS__SERVER__MDNS": "false", "JARVIS__UPDATES__AUTO_CHECK": "false",
                "JARVIS__SECURITY__API_REQUESTS_PER_SECOND": "1000", "JARVIS__VOICE__ASR__MODEL": whisper})
    if not voice:
        env.update({"JARVIS__VOICE__ASR__ENGINE": "disabled", "JARVIS__VOICE__WAKE__ENGINE": "disabled",
                    "JARVIS__VOICE__TTS__ENGINE": "tone"})
    t0 = time.perf_counter()
    proc = subprocess.Popen([sys.executable, "-m", "jarvis.main", "--data-dir", str(data), "--host", "127.0.0.1",
                             "--port", str(port), "--log-level", "WARNING"], env=env, cwd=ROOT,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}/api/v1"
    out: dict = {"speech_engines": voice, "whisper": whisper if voice else None}
    try:
        while True:
            if proc.poll() is not None:
                return {"error": f"jarvisd exited with {proc.returncode}"}
            try:
                urllib.request.urlopen(base + "/health", timeout=1).read()
                break
            except OSError:
                if time.perf_counter() - t0 > 120:
                    return {"error": "jarvisd did not become healthy in 120 s"}
                time.sleep(0.05)
        out["start_to_healthy_ms"] = round((time.perf_counter() - t0) * 1000)
        jar = CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        code = json.loads(opener.open(base + "/setup/status").read())["setup_code"]
        req = urllib.request.Request(base + "/setup", json.dumps({"setup_code": code, "username": "bench",
                                     "password": "Benchmark-Pass-42", "pin": "2468"}).encode(),
                                     {"content-type": "application/json"})
        opener.open(req).read()
        # let engines finish loading (they load in the background after start-up)
        if voice:
            for _ in range(240):
                st = json.loads(opener.open(base + "/voice/status").read())
                engines = st.get("engines") or {}
                if engines and all(v.get("ok") for v in engines.values()):
                    break
                time.sleep(0.5)
            out["engines_ready_ms"] = round((time.perf_counter() - t0) * 1000)
        time.sleep(5)
        out["rss_idle_mb"] = _rss_mb(proc.pid)
        samples = []
        for _ in range(requests):
            t = time.perf_counter()
            opener.open(base + "/health").read()
            samples.append((time.perf_counter() - t) * 1000)
        out["http_health"] = stats(samples)
        samples, local = [], 0
        for i in range(requests):
            body = json.dumps({"text": ASK_PHRASES[i % len(ASK_PHRASES)]}).encode()
            t = time.perf_counter()
            reply = json.loads(opener.open(urllib.request.Request(base + "/assistant/ask", body,
                                                                  {"content-type": "application/json"})).read())
            samples.append((time.perf_counter() - t) * 1000)
            local += reply.get("level") == 1 and bool(reply.get("intent")) and not reply.get("error")
        out["http_ask_local"] = stats(samples) | {"handled_by_local_intent": f"{local}/{requests}"}
        out["rss_after_requests_mb"] = _rss_mb(proc.pid)
        t = time.perf_counter()
        proc.terminate()
        proc.wait(30)
        out["sigterm_to_exit_ms"] = round((time.perf_counter() - t) * 1000)
    finally:
        if proc.poll() is None:
            proc.kill()
        subprocess.run(["rm", "-rf", str(data)], check=False)
    return out


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--models", type=Path, default=ROOT / "var" / "models")
    p.add_argument("--whisper", default="base.en")
    p.add_argument("--voice", default="en_GB-alan-medium")
    p.add_argument("--rounds", type=int, default=200, help="parser rounds over all phrases")
    p.add_argument("--requests", type=int, default=100, help="HTTP requests per endpoint")
    p.add_argument("--skip-voice", action="store_true")
    p.add_argument("--skip-process", action="store_true")
    p.add_argument("--json", type=Path, help="also write the results here")
    args = p.parse_args()
    for var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        os.environ.pop(var, None)

    res: dict = {"machine": machine()}
    print(json.dumps(res["machine"], indent=2), flush=True)
    res["parser"] = bench_parser(args.rounds)
    print("parser:", json.dumps(res["parser"]), flush=True)
    if not args.skip_voice:
        res["voice"] = asyncio.run(bench_voice(args.models, args.whisper, args.voice))
        print("voice:", json.dumps(res["voice"], indent=2), flush=True)
    if not args.skip_process:
        res["process_no_voice"] = bench_process(False, args.models, args.requests)
        print("jarvisd without speech engines:", json.dumps(res["process_no_voice"], indent=2), flush=True)
        if not args.skip_voice and (args.models / "piper").exists():
            res["process_voice"] = bench_process(True, args.models, args.requests, args.whisper)
            print("jarvisd with speech engines:", json.dumps(res["process_voice"], indent=2), flush=True)
    if args.json:
        args.json.write_text(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
