# ADR-0008: A local model answers everyday questions; Claude is kept for big jobs

- Status: **Superseded** by [ADR-0009](0009-claude-only-again.md) (14 December 2026): the local model
  was removed before it was released. Accepted 4 December 2026; it amended
  [ADR-0004](0004-claude-only-llm.md). The code, the evaluation report and its results are in the
  git history, up to commit `4b9c42f`.

## Context

ADR-0004 made Claude the only language model. Claude can only be used by other software through
the Claude API, which is prepaid and separate from a claude.ai subscription. The owner can't
risk charges, so they asked for a model that runs at home and answers basic questions, with the
Claude integration kept but set aside for big jobs.

The owner chose:

- the JARVIS computer: a Raspberry Pi 5 or 4 with 8 GB;
- a free, openly licensed model, not Llama (and so not Gemma either, whose terms are similar);
- facts, everyday help, and homework and explaining (not chat);
- Wikipedia as a reference when online, the model alone when offline.

The model can't run on the Echo Dot itself: the Dot has 512 MB of memory, and the smallest
useful model needs well over 1 GB.

## Decision

1. **An optional local engine**, `ai.local`, runs a GGUF model in-process through
   llama-cpp-python (MIT), which builds llama.cpp (MIT). It's installed with
   `install.sh --local-ai` or `--build-arg LOCAL_AI=1`, and is off when not installed.
2. **Only evaluated, openly licensed models are offered.** Each is pinned by repository commit
   and SHA-256 in `scripts/fetch_models.py`, and measured with `scripts/eval_local_ai.py`
   before it's offered. All four candidates are Apache 2.0. The default is **SmolLM3-3B**,
   which the evaluation (`docs/reports/local-ai-evaluation.md`, now only in the git history) found most accurate (154 of 162
   hand-marked answers right). SmolLM2-1.7B came within two answers and is faster; it's
   offered as the choice for a slower computer.
3. **Routing**, in order:
   1. built-in skills, which answer exactly: sums are worked out by a calculator, spellings
      letter by letter, and so on;
   2. honesty guards: questions only the household could answer ("what did I have for
      breakfast") and events after the current year get a plain "I can't know that" rather than
      a guess;
   3. the local model, for basic questions;
   4. Claude, if connected, for big jobs (essays, stories, code, plans, long or detailed
      requests) and whenever the owner names it ("use Sonnet for this").

   Without Claude, a big job gets a short explanation, or a rough local attempt with a warning
   if the owner turns that on.
4. **Wikipedia grounding.** For factual questions, JARVIS sends a short topic (for example
   "capital of peru") to Wikipedia. It keeps the first hit if that mentions most of the topic's
   words, otherwise takes the most relevant of the top three (passing over films, books and the
   like), and drops the article if it mentions under half of them. The model gets the article's
   summary and the search passage that matched, marked as untrusted reference data. It waits at most 4 seconds; offline, the model answers
   alone. Questions about wording (meanings, spellings, plurals) and everyday how-to questions
   aren't looked up, because search results for them mislead more often than they help.
5. **Same boundaries as Claude.** The model has no tools: it produces text, which is cleaned
   for speech. It needs the `ai.use` permission (so guests can't use it), and conversations are
   kept only briefly. Changing `ai.local.model` needs re-authentication, because native code
   reads the file.

## Alternatives considered

- **Run the model on the Echo Dot.** Not possible: 512 MB of memory.
- **Llama 3.2 and Gemma 3.** Capable at this size, but excluded by the owner's licence choice.
- **Ollama, or llama.cpp's own server, as a separate service.** Another service to install,
  update and secure. In-process is simpler, at a cost: a crash in native code stops `jarvisd`,
  and systemd restarts it.
- **An offline copy of Wikipedia.** It would need hundreds of megabytes even for the Simple
  English edition, plus a search index and a way to keep it up to date. Deferred.
- **Other openly licensed models**, such as Phi-4-mini (MIT) and IBM Granite (Apache 2.0),
  weren't evaluated in this round. Adding one means pinning the file in `fetch_models.py` and
  running the evaluation.

## Consequences

- Everyday questions are free, need no account, and stay in the house, apart from the short
  topic sent to Wikipedia (which the owner can switch off).
- Small models are often confidently wrong. The guide, the Control Centre and the evaluation
  report say so, and every wrong answer seen in testing is listed in the report.
- The model takes about 2 to 4 GB of memory, depending on the model (about 4 GB for the
  default), and building llama.cpp adds a compiler to the JARVIS computer.
- In the evaluation, Wikipedia didn't make answers more accurate overall: a misleading search
  result broke about as many answers as a good one fixed, and it delays the first words by one
  to two seconds. It stays on, as the owner chose, and better article choice is on the
  [roadmap](../../ROADMAP.md).
- Speed and memory use on a Raspberry Pi haven't been measured yet: every figure so far comes
  from a 4-core x86_64 development machine.
- Claude remains the better choice for anything that matters, and is still available.
