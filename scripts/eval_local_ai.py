#!/usr/bin/env python3
"""Measure how well local AI models answer everyday questions, through JARVIS's own code path.

    .venv/bin/python scripts/eval_local_ai.py ~/models/SmolLM3-Q4_K_M.gguf
    .venv/bin/python scripts/eval_local_ai.py a.gguf b.gguf --wikipedia both --json results.json

Each question in scripts/local_ai_questions.json (or another set given with --questions, such as
scripts/local_ai_holdout.json) is asked exactly as JARVIS would ask it by
voice (same system prompt, same Wikipedia look-up, same clean-up of the answer), and the answer is
marked right if it matches every expected pattern. Wikipedia summaries are fetched once and cached
(--cache), so every model sees the same reference text. Questions JARVIS answers itself (sums,
spellings) go through its skills, as they would by voice, and are marked as such.

The marking is automatic, so read the answers it prints (-v prints them all): some marked wrong
are right in a way the pattern didn't expect, and some marked right are wrong (the right year with
the wrong day, say). docs/reports/local-ai-evaluation.md marks every answer by hand as well.
Run it on the computer you'll use, because speed depends heavily on the processor, and give it
one model at a time for clean memory figures.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import re
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))


def rss_mb(field: str = "VmRSS") -> float | None:
    """Resident memory in MB (VmRSS), or the process's peak so far (VmHWM). Linux only."""
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith(field + ":"):
                return round(int(line.split()[1]) / 1024)
    except OSError:
        return None
    return None


def cpu_name() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.lower().startswith(("model name", "hardware", "model\t")):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or platform.machine()


def mark(answer: str, expect: list[str]) -> bool:
    return all(re.search(p, answer, re.I) for p in expect)


async def run(args) -> dict:
    from jarvis.runtime import JarvisRuntime

    questions = json.loads(Path(args.questions).read_text())["questions"]
    if args.category:
        questions = [q for q in questions if q["category"] in args.category]
    cache_path = Path(args.cache)
    cache = json.loads(cache_path.read_text()) if cache_path.exists() else {}

    data = Path(tempfile.mkdtemp(prefix="jarvis-eval-"))
    rt = JarvisRuntime(data, environ={"JARVIS__SERVER__MDNS": "false"}, configure_logs=False,
                       enable_network_services=False)
    real_wikipedia = rt.search.wikipedia

    async def cached_wikipedia(query: str):
        if query not in cache:
            cache[query] = await real_wikipedia(query)
            cache_path.write_text(json.dumps(cache, indent=1))
        return cache[query]

    rt.search.wikipedia = cached_wikipedia
    modes = {"both": [True, False], "on": [True], "off": [False]}[args.wikipedia]
    results = {"machine": {"cpu": cpu_name(), "cores": os.cpu_count(), "arch": platform.machine(),
                           "python": platform.python_version()},
               "date": time.strftime("%Y-%m-%d"), "runs": []}
    for model in args.models:
        path = Path(model).resolve()
        rt.config_manager.update("ai.local.model", str(path))
        if args.threads:
            rt.config_manager.update("ai.local.threads", args.threads)
        before = rss_mb()
        started = time.monotonic()
        await rt.local_ai.preload()
        ok, reason = rt.local_ai.available()
        if not ok:
            print(f"{path.name}: {reason}")
            continue
        load_s = time.monotonic() - started
        loaded_rss = rss_mb()
        for wiki in modes:
            rt.config_manager.update("ai.local.check_wikipedia", wiki)
            rows = []
            for q in questions:
                skill = rt.assistant.parser.parse(q["q"])
                try:
                    if skill is not None:  # JARVIS answers this itself (a sum, a spelling): no model involved
                        reply = await rt.assistant.handle(q["q"], source="voice")
                        text, ms, first, toks, used, by = reply.speech, 0, None, 0, False, skill.name
                    else:
                        a = await rt.local_ai.answer(q["q"], voice=True)
                        text, ms, first = a.text, a.latency_ms, a.first_words_ms
                        toks, used = a.answer_tokens, bool(a.reference)
                        by = "guard" if a.data.get("guarded") else "model"
                except Exception as exc:  # noqa: BLE001 - record and carry on
                    text, ms, first, toks, used, by = f"ERROR {exc}", 0, None, 0, False, "error"
                right = mark(text, q["expect"])
                rows.append({**q, "answer": text, "right": right, "ms": ms, "first_words_ms": first,
                             "answer_tokens": toks, "used_wikipedia": used, "answered_by": by})
                if args.verbose or not right:
                    print(f"  {'ok ' if right else 'XX '} [{q['category']}] ({by}) {q['q']} -> {text[:160]}")
            by_cat = {}
            for r in rows:
                by_cat.setdefault(r["category"], []).append(r["right"])
            gen = [r for r in rows if r["ms"] and r["answered_by"] == "model"]
            run_ = {
                "model": path.name, "size_mb": round(path.stat().st_size / 2**20), "wikipedia": wiki,
                "right": sum(r["right"] for r in rows), "total": len(rows),
                "by_category": {c: f"{sum(v)}/{len(v)}" for c, v in by_cat.items()},
                "answered_by": {b: sum(r["answered_by"] == b for r in rows) for b in {r["answered_by"] for r in rows}},
                "median_ms": round(statistics.median(r["ms"] for r in gen)) if gen else None,
                "median_first_words_ms": round(statistics.median(r["first_words_ms"] for r in gen
                                                                 if r["first_words_ms"] is not None)) if gen else None,
                "tokens_per_second": round(sum(r["answer_tokens"] for r in gen) / (sum(r["ms"] for r in gen) / 1000), 1)
                if gen else None,
                "load_seconds": round(load_s, 1), "rss_mb_added": (loaded_rss - before) if before and loaded_rss else None,
                "peak_rss_mb": rss_mb("VmHWM"),  # whole process, so measure one model per run for a clean figure
                "rows": rows,
            }
            results["runs"].append(run_)
            print(f"{path.name} wikipedia={'on' if wiki else 'off'}: {run_['right']}/{run_['total']} right "
                  f"{run_['by_category']} · median {run_['median_ms']} ms (first words {run_['median_first_words_ms']} ms)"
                  f" · {run_['tokens_per_second']} tokens/s · load {run_['load_seconds']} s · +{run_['rss_mb_added']} MB"
                  f" (peak {run_['peak_rss_mb']} MB)")
        await rt.local_ai.close()
    rt.close()
    return results


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("models", nargs="+", help="GGUF model files")
    ap.add_argument("--questions", default=str(ROOT / "scripts" / "local_ai_questions.json"))
    ap.add_argument("--wikipedia", choices=["both", "on", "off"], default="both")
    ap.add_argument("--category", action="append", help="only this category (repeatable)")
    ap.add_argument("--threads", type=int, default=0)
    ap.add_argument("--cache", default=str(Path(tempfile.gettempdir()) / "jarvis-eval-wikipedia.json"))
    ap.add_argument("--json", help="write full results here")
    ap.add_argument("-v", "--verbose", action="store_true", help="print every answer, not just wrong ones")
    args = ap.parse_args()
    results = asyncio.run(run(args))
    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=1))


if __name__ == "__main__":
    main()
