# Local AI model evaluation

How well four small, openly licensed models answer everyday questions through JARVIS, and why the default was chosen. Every figure here was measured by `scripts/eval_local_ai.py`. Nothing is estimated or copied from elsewhere. The decision is recorded in [ADR-0008](../adr/0008-local-model-for-everyday-questions.md).

> **Only one machine has been measured: the 4-core x86_64 development machine.** It is not a Raspberry Pi. ARM cores are slower, so expect answers to take longer on a Pi. When someone measures a Pi, add a section below with its name ([checklist](../testing/hardware-acceptance-checklist.md), A12–A15).

> **Work in progress (4 December 2026).** The method is final; the results are being measured and will be added below with every wrong answer.

## What was tested

### The questions

Two sets, both in `scripts/`:

| Set | Questions | Purpose |
|---|---|---|
| `local_ai_questions.json` (the **tuning set**) | 51: 18 facts, 14 everyday help, 16 homework and explaining, 3 honesty | Written first, to match what the owner asked the model to handle. JARVIS's routing was adjusted on it: the Wikipedia look-up rules, the honesty guards, the weather parser and the first-aid note were all changed after seeing answers to these questions. Its scores flatter JARVIS. |
| `local_ai_holdout.json` (the **held-out set**) | 30: 10 facts, 8 everyday help, 10 homework and explaining, 2 honesty | Written after the tuning was finished, and never used to change JARVIS. This is the fairer measure of questions nobody tuned for. |

Each question goes through JARVIS's own code, exactly as a spoken question would: the intent parser and skills first (sums and spellings are answered by JARVIS, not the model), then the honesty guards, then the model, with the voice system prompt (British English, two or three short sentences, *normal* answer length) and the same clean-up before speaking.

### Wikipedia

Each model was run twice on each set: **Wikipedia on** (JARVIS looks the topic up first and gives the model the summary and the matching search passage) and **Wikipedia off** (the model alone, as when the JARVIS computer is offline).

Wikipedia rate-limits the shared address the development machine uses (HTTP 429), so the search results and summaries were fetched once, slowly, and saved 4 December 2026. Every model read exactly the same reference text. JARVIS's own article-choosing code was run on the saved results, so the references are the ones JARVIS would have used.

### Marking

Every answer was marked twice:

- **Automatically**, by the patterns in the question files: an answer must match every pattern for its question. The patterns are loose in places: "1945" accepts "the war ended on 8 August 1945", which is wrong.
- **By hand**, by reading every answer. An answer is **wrong** if it states something false that matters to the question (a wrong date, a wrong quantity, unsafe advice) or doesn't answer it. Small extra slips that don't change the answer are noted but not counted.

The hand marks are the ones the decision rests on. Every answer marked wrong by hand is listed under [Wrong answers](#wrong-answers).

### Models

All four are Apache 2.0, in GGUF format, pinned in `scripts/fetch_models.py` by repository commit and SHA-256.

| Model | File | Size | Source (Hugging Face) | Base model |
|---|---|---|---|---|
| Qwen3.5-0.8B | `Qwen3.5-0.8B-Q8_0.gguf` | 795 MB | `ggml-org/Qwen3.5-0.8B-GGUF` @ `1c0b529` | Qwen/Qwen3.5-0.8B |
| Qwen3.5-2B | `Qwen3.5-2B-Q4_K_M.gguf` | 1,221 MB | `unsloth/Qwen3.5-2B-GGUF` @ `f6d5376` | Qwen/Qwen3.5-2B |
| SmolLM2-1.7B | `smollm2-1.7b-instruct-q4_k_m.gguf` | 1,007 MB | `HuggingFaceTB/SmolLM2-1.7B-Instruct-GGUF` @ `2d4a76a` | HuggingFaceTB/SmolLM2-1.7B-Instruct |
| SmolLM3-3B | `SmolLM3-Q4_K_M.gguf` | 1,827 MB | `ggml-org/SmolLM3-3B-GGUF` @ `4965cb6` | HuggingFaceTB/SmolLM3-3B |

Excluded by the owner's licence choice: Llama and Gemma. Not evaluated in this round: Phi-4-mini (MIT) and IBM Granite (Apache 2.0).

### Machine and settings

| | |
|---|---|
| Date | 4 December 2026 |
| CPU | Intel Xeon Processor @ 2.10 GHz, 4 cores (virtualised) |
| Memory | 16 GB |
| OS | Linux 6.18 (x86_64), Python 3.13 |
| Engine | llama-cpp-python 0.3.38 (llama.cpp), built from source |
| Settings | JARVIS defaults: 4 threads, temperature 0.2, at most 160 answer tokens, 2,048-token context |

Each model ran in its own process, one after another, with nothing else using the processor, so the memory figures belong to that model alone. Building llama.cpp from source with `GGML_NATIVE=OFF` took 173 seconds on this machine.

## Results

Being measured.

## Wrong answers

Listed here once the runs finish.
