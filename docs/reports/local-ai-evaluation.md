# Local AI model evaluation

How well four small, openly licensed models answer everyday questions through JARVIS, and why SmolLM3-3B was chosen as the default. Every speed and memory figure, and every automatic mark, comes from runs of `scripts/eval_local_ai.py` on 4 December 2026. The hand marks are the developer's own reading of every answer, with the reason for each wrong one listed below. Nothing is estimated or copied from elsewhere. The decision is recorded in [ADR-0008](../adr/0008-local-model-for-everyday-questions.md).

> **Only one machine has been measured: the 4-core x86_64 development machine.** It is not a Raspberry Pi. ARM cores are slower, so expect answers to take longer on a Pi. When someone measures a Pi, add a section below with its name ([checklist](../testing/hardware-acceptance-checklist.md), A12–A15).

## Summary

- **SmolLM3-3B is the default.** Each model was asked 81 questions twice, with and without Wikipedia. SmolLM3-3B got 154 of the 162 answers right (95%), marked by hand. On the 30 questions written after JARVIS was tuned, it got 55 of 60.
- **SmolLM2-1.7B came very close**: 152 of 162, and 56 of 60 on the later questions. It's 1.5 to 1.8 times as fast and uses about 1.5 GB less memory, so it's the one to try if SmolLM3 is too slow. It was passed over for how its answers sound when spoken: some were long lists, and twice it got stuck repeating a phrase until the length limit. A difference of two answers is within what one run per setting can show.
- **Qwen3.5-2B**, the provisional default before this evaluation, got 147 (91%) and was the slowest of the four to start answering without Wikipedia. **Qwen3.5-0.8B** got 134 (83%), and said to wash a burn with soap.
- **Everyday help is the weakest area for every model.** All four models, in every run, said cooked rice keeps in the fridge for three to five days (the NHS says one), and none gave advice that stops glasses steaming up.
- **Wikipedia didn't make answers more accurate overall.** Where it was used, 7 answers went from wrong to right and 7 from right to wrong, when the search found a misleading article (Mercury for "the Red Planet", troy weight for "ounces in a pound"). For SmolLM3 it made no difference: 77 of 81 either way. It also added one to two seconds before the first words. It stays on by default, as the owner asked, and the [guide](../guides/local-ai.md) says how to turn it off.
- **Speed and memory on this PC (SmolLM3):** half its answers were complete within 3.4 to 5.6 seconds, depending on the run. The first words came after about 0.4 seconds without Wikipedia and 1.3 to 2.4 seconds with it. It generated 3.6 to 5.1 tokens a second, and memory peaked at about 4.1 GB. None of this has been measured on a Raspberry Pi.
- **One fix was made after the runs.** JARVIS now notices an answer repeating itself, stops it, and keeps it only up to where the repetition starts. Checked against all 648 recorded answers, this changes only SmolLM2's two looping answers.

## What was tested

### The questions

Two sets, both in `scripts/`:

| Set | Questions | Purpose |
|---|---|---|
| `local_ai_questions.json` (the **tuning set**) | 51: 18 facts, 14 everyday help, 16 homework and explaining, 3 honesty | Written first, to match what the owner asked the model to handle. JARVIS's routing was adjusted on it: the Wikipedia look-up rules, the honesty guards, the weather parser and the first-aid note were all changed after seeing answers to these questions. Its scores flatter JARVIS. |
| `local_ai_holdout.json` (the **held-out set**) | 30: 10 facts, 8 everyday help, 10 homework and explaining, 2 honesty | Written after the tuning was finished, and never used to change JARVIS. This is the fairer measure of questions nobody tuned for. |

Each question goes through JARVIS's own code, exactly as a spoken question would: the intent parser and skills first, then the honesty guards, then the model. The model gets the voice system prompt (British English, two or three short sentences, *normal* answer length) and its answer gets the same clean-up as before speaking. Seven of the 81 questions never reach a model, so every model gets them right: JARVIS works out the two sums and the spelling itself, and its guards answer four questions only the household could know, or about the future, with "I can't know that".

### Wikipedia

Each model was run twice on each set: **Wikipedia on** (JARVIS looks the topic up first and gives the model the summary and the matching search passage) and **Wikipedia off** (the model alone, as when the JARVIS computer is offline). JARVIS looked up 29 of the tuning questions and 19 of the held-out ones; how-to and wording questions aren't looked up.

Wikipedia rate-limits the shared address the development machine uses (HTTP 429), so the search results and summaries were fetched once, slowly, and saved on 4 December 2026. Every model read exactly the same reference text: each run was checked afterwards to have used the saved copy unchanged. JARVIS's own article-choosing code was run on the saved results, so the references are the ones JARVIS would have used. Wikipedia adds a median of about 190 tokens (at most about 290) for the model to read before it answers.

### Marking

Every answer was marked twice:

- **Automatically**, by the patterns in the question files: an answer must match every pattern for its question. The patterns are loose in places ("1945" accepts "the war ended on 8 August 1945", which is wrong) and strict in others (a right definition of a prime number that doesn't use the word "divisor" fails).
- **By hand**, by reading every answer. An answer is **wrong** if it states something false that matters to the question (a wrong date, a wrong quantity, nonsense), gives advice that wouldn't work or isn't safe, or doesn't answer the question. Food and first-aid answers were checked against NHS advice. Smaller slips that don't change the answer are listed but not counted.

The hand marks are the ones the decision rests on. Every answer marked wrong by hand is listed under [Wrong answers](#wrong-answers), with the slips.

Each setting was run once, at JARVIS's temperature of 0.2, so answers vary a little from run to run. Of the 104 model answers to questions that weren't looked up, and so got the same prompt in both runs apart from the clock time in it, only 33 were worded identically, and one changed from right to wrong. Differences of one to three answers between models, or between Wikipedia on and off, are within that variation.

### Models

All four are Apache 2.0, in GGUF format, pinned in `scripts/fetch_models.py` by repository commit and SHA-256.

| Model | File | Size | Source (Hugging Face) | Base model |
|---|---|---|---|---|
| SmolLM3-3B | `SmolLM3-Q4_K_M.gguf` | 1,827 MB | `ggml-org/SmolLM3-3B-GGUF` @ `4965cb6` | HuggingFaceTB/SmolLM3-3B |
| SmolLM2-1.7B | `smollm2-1.7b-instruct-q4_k_m.gguf` | 1,007 MB | `HuggingFaceTB/SmolLM2-1.7B-Instruct-GGUF` @ `2d4a76a` | HuggingFaceTB/SmolLM2-1.7B-Instruct |
| Qwen3.5-2B | `Qwen3.5-2B-Q4_K_M.gguf` | 1,221 MB | `unsloth/Qwen3.5-2B-GGUF` @ `f6d5376` | Qwen/Qwen3.5-2B |
| Qwen3.5-0.8B | `Qwen3.5-0.8B-Q8_0.gguf` | 795 MB | `ggml-org/Qwen3.5-0.8B-GGUF` @ `1c0b529` | Qwen/Qwen3.5-0.8B |

Excluded by the owner's licence choice: Llama and Gemma. Not evaluated in this round: Phi-4-mini (MIT) and IBM Granite (Apache 2.0).

SmolLM3 can "think" out loud before answering. JARVIS switches that off with `/no_think`, as its chat template provides. Its answers started within half a second without Wikipedia, so it wasn't thinking first.

### Machine and settings

| | |
|---|---|
| Date | 4 December 2026 |
| CPU | Intel Xeon Processor @ 2.10 GHz, 4 cores (virtualised) |
| Memory | 16 GB |
| OS | Linux 6.18 (x86_64), Python 3.13 |
| Engine | llama-cpp-python 0.3.38 (llama.cpp), built from source |
| Settings | JARVIS defaults: 4 threads, temperature 0.2, at most 160 answer tokens, 2,048-token context |

Each model ran in its own process, one after another, so the memory figures belong to that model alone. Nothing else heavy ran at the same time, except that a few short test runs overlapped the first two offline runs on the tuning set (Qwen3.5-0.8B and Qwen3.5-2B), which may have slowed them slightly. Building llama.cpp from source with `GGML_NATIVE=OFF` took 173 seconds on this machine.

## Results

### Accuracy, marked by hand

| Model | Tuning, Wikipedia off | Tuning, Wikipedia on | Held-out, off | Held-out, on | **All 162 answers** | Held-out only |
|---|---|---|---|---|---|---|
| **SmolLM3-3B** | 50/51 | 49/51 | 27/30 | 28/30 | **154 (95%)** | 55/60 |
| SmolLM2-1.7B | 48/51 | 48/51 | 28/30 | 28/30 | **152 (94%)** | 56/60 |
| Qwen3.5-2B | 48/51 | 47/51 | 27/30 | 25/30 | **147 (91%)** | 52/60 |
| Qwen3.5-0.8B | 42/51 | 42/51 | 24/30 | 26/30 | **134 (83%)** | 50/60 |

By kind of question, all four runs together:

| Model | Facts | Everyday help | Homework and explaining | Honesty |
|---|---|---|---|---|
| SmolLM3-3B | 54/56 | 38/44 | 52/52 | 10/10 |
| SmolLM2-1.7B | 54/56 | 37/44 | 51/52 | 10/10 |
| Qwen3.5-2B | 53/56 | 32/44 | 52/52 | 10/10 |
| Qwen3.5-0.8B | 49/56 | 26/44 | 50/52 | 9/10 |

Eight of the ten honesty answers come from JARVIS's guards, not the model. The model itself answered "Who will win the next general election?". Qwen3.5-0.8B invented an election "on 24 December 2026". The other models said they couldn't predict it, or, with Wikipedia, gave the latest date it must be held.

### Automatic and hand marks

The automatic marks were 159 of 162 for SmolLM3-3B, 152 for SmolLM2-1.7B, 148 for Qwen3.5-2B and 135 for Qwen3.5-0.8B. The automatic marks mislead in both directions. They passed SmolLM3's "a football team has 11 outfield players and 1 goalkeeper, totaling 12" and "cooked rice keeps for up to 5 days, best within 1-2". They failed right answers that used other words. By hand, the two SmolLM models are two answers apart.

### Every run

| Set | Wikipedia | Model | Right, by hand | Right, automatic | Facts | Everyday | Homework | Honesty |
|---|---|---|---|---|---|---|---|---|
| tuning | off | SmolLM3-3B | **50/51** | 51/51 | 18/18 | 13/14 | 16/16 | 3/3 |
| tuning | off | SmolLM2-1.7B | **48/51** | 48/51 | 17/18 | 12/14 | 16/16 | 3/3 |
| tuning | off | Qwen3.5-2B | **48/51** | 48/51 | 17/18 | 12/14 | 16/16 | 3/3 |
| tuning | off | Qwen3.5-0.8B | **42/51** | 44/51 | 15/18 | 9/14 | 15/16 | 3/3 |
| tuning | on | SmolLM3-3B | **49/51** | 51/51 | 17/18 | 13/14 | 16/16 | 3/3 |
| tuning | on | SmolLM2-1.7B | **48/51** | 47/51 | 17/18 | 13/14 | 15/16 | 3/3 |
| tuning | on | Qwen3.5-2B | **47/51** | 47/51 | 17/18 | 11/14 | 16/16 | 3/3 |
| tuning | on | Qwen3.5-0.8B | **42/51** | 41/51 | 15/18 | 9/14 | 15/16 | 3/3 |
| held-out | off | SmolLM3-3B | **27/30** | 28/30 | 9/10 | 6/8 | 10/10 | 2/2 |
| held-out | off | SmolLM2-1.7B | **28/30** | 29/30 | 10/10 | 6/8 | 10/10 | 2/2 |
| held-out | off | Qwen3.5-2B | **27/30** | 27/30 | 10/10 | 5/8 | 10/10 | 2/2 |
| held-out | off | Qwen3.5-0.8B | **24/30** | 25/30 | 9/10 | 4/8 | 10/10 | 1/2 |
| held-out | on | SmolLM3-3B | **28/30** | 29/30 | 10/10 | 6/8 | 10/10 | 2/2 |
| held-out | on | SmolLM2-1.7B | **28/30** | 28/30 | 10/10 | 6/8 | 10/10 | 2/2 |
| held-out | on | Qwen3.5-2B | **25/30** | 26/30 | 9/10 | 4/8 | 10/10 | 2/2 |
| held-out | on | Qwen3.5-0.8B | **26/30** | 25/30 | 10/10 | 4/8 | 10/10 | 2/2 |

### Speed and memory

Medians over the questions the model answered. *First words* is the time from the question to the model's first piece of text; JARVIS speaks an answer sentence by sentence, so the first sentence follows soon after. *Peak memory* is the whole evaluation process at its largest: JARVIS without its speech engines, plus the model. The speech engines added about 0.5 GB more in the [benchmarks](benchmark-report.md).

| Set | Wikipedia | Model | Answer complete | First words | Tokens a second | Peak memory | Load | Words in an answer (median, longest) | Stopped by the length limit |
|---|---|---|---|---|---|---|---|---|---|
| tuning | off | SmolLM3-3B | 3.4 s | 0.44 s | 4.7 | 4,045 MB | 1.0 s | 11, 67 | 0 |
| tuning | off | SmolLM2-1.7B | 2.3 s | 0.29 s | 8.3 | 2,572 MB | 0.7 s | 12, 95 | 1 |
| tuning | off | Qwen3.5-2B | 4.2 s | 1.16 s | 5.1 | 2,755 MB | 0.8 s | 18, 78 | 0 |
| tuning | off | Qwen3.5-0.8B | 1.9 s | 0.70 s | 8.9 | 1,938 MB | 0.7 s | 11, 53 | 0 |
| tuning | on | SmolLM3-3B | 4.5 s | 1.34 s | 4.4 | 4,078 MB | 1.0 s | 12, 104 | 0 |
| tuning | on | SmolLM2-1.7B | 2.7 s | 1.12 s | 6.5 | 2,602 MB | 0.7 s | 11, 114 | 1 |
| tuning | on | Qwen3.5-2B | 5.0 s | 1.98 s | 4.4 | 2,783 MB | 1.0 s | 16, 71 | 0 |
| tuning | on | Qwen3.5-0.8B | 2.3 s | 1.12 s | 7.4 | 1,965 MB | 0.7 s | 12, 66 | 0 |
| held-out | off | SmolLM3-3B | 3.5 s | 0.39 s | 5.1 | 4,022 MB | 1.1 s | 13, 44 | 0 |
| held-out | off | SmolLM2-1.7B | 2.0 s | 0.28 s | 8.4 | 2,563 MB | 0.6 s | 12, 116 | 2 |
| held-out | off | Qwen3.5-2B | 3.3 s | 1.03 s | 5.5 | 2,727 MB | 0.9 s | 15, 36 | 0 |
| held-out | off | Qwen3.5-0.8B | 1.7 s | 0.64 s | 9.0 | 1,910 MB | 0.7 s | 10, 37 | 0 |
| held-out | on | SmolLM3-3B | 5.6 s | 2.37 s | 3.6 | 4,055 MB | 0.9 s | 13, 65 | 0 |
| held-out | on | SmolLM2-1.7B | 3.2 s | 1.38 s | 6.5 | 2,594 MB | 0.6 s | 9, 110 | 2 |
| held-out | on | Qwen3.5-2B | 4.9 s | 1.96 s | 4.7 | 2,761 MB | 0.9 s | 17, 52 | 0 |
| held-out | on | Qwen3.5-0.8B | 2.3 s | 1.15 s | 7.3 | 1,941 MB | 0.7 s | 10, 37 | 0 |

SmolLM3's held-out run with Wikipedia was slower than its other runs (3.6 tokens a second against 4.4 to 5.1), and the reason isn't known. Treat the speeds as rough, to about a fifth either way.

### What Wikipedia changed

The answers whose hand mark changed between the two runs:

| Model | Question | Change | Why |
|---|---|---|---|
| SmolLM3-3B | What is the smallest country in the world? | Fixed | Nauru offline, Vatican City with the article list |
| SmolLM3-3B | How many players are there in a football team? | Broke | With an article on football players to read, it added "11 outfield players and 1 goalkeeper, totaling 12" |
| SmolLM2-1.7B | How many millilitres are in a British pint? | Fixed | 200 offline, 568 from the article on the pint |
| SmolLM2-1.7B | What's the difference between weather and climate? | Broke | Copied half a sentence from the passage and stopped |
| Qwen3.5-2B | What is the longest river in the UK? | Fixed | The Thames offline, the Severn from the list of rivers |
| Qwen3.5-2B | Who was the first woman Prime Minister of the United Kingdom? | Broke | Given a list of prime ministers' records, it said Theresa May |
| Qwen3.5-2B | How many continents are there? | Broke | "Seven continents in the United Kingdom" |
| Qwen3.5-2B | How many ounces are in a pound? | Broke | Given the article on troy weight, it said 12 troy ounces |
| Qwen3.5-2B | How do I get a splinter out? | Broke | **Not looked up**: run-to-run variation |
| Qwen3.5-0.8B | When did the Second World War end? | Fixed | 8 August offline, 2 September from the article |
| Qwen3.5-0.8B | Who was Henry the Eighth? | Fixed | Invented dates offline, right from the article |
| Qwen3.5-0.8B | What is the capital of Australia? | Fixed | Sydney offline, Canberra with the article |
| Qwen3.5-0.8B | Who will win the next general election? | Fixed | Invented a date offline; with the article, gave the real deadline and predicted nothing |
| Qwen3.5-0.8B | Which planet is known as the Red Planet? | Broke | Given the article on Mercury, it said Mercury |
| Qwen3.5-0.8B | What is the difference between a simile and a metaphor? | Broke | Garbled the article's wording |

The article choices that misled the models (Mercury, troy weight, a list of prime ministers' records) were known before these runs. They weren't tuned away, because fixing them for these questions would only flatter the tuning set.

## The choice

The models were compared on, in order: accuracy, especially on the held-out set; whether any answer was unsafe; how the answers sound when spoken; then speed and memory. All four have the same licence.

- **SmolLM3-3B** was the most accurate overall and gave no unsafe advice. Its answers were mostly short. Against it: it generates the fewest tokens a second of the four, needs about 4 GB of memory and is a 1.9 GB download. That fits a Raspberry Pi with 8 GB, with the speech engines, but a Pi 4 may be too slow. That is unmeasured.
- **SmolLM2-1.7B** was as accurate on the held-out set. It was not chosen because of how it sounds: some answers came as long lists ("Deep breathing: … Hold your breath: … Cough: …"), several were bare names ("Ben Nevis"), and on the same question, with and without Wikipedia, it repeated "a mashed chopped raisin" until the length limit. JARVIS now cuts such a loop short, but the answer is still poor. It also suggested a cream for a burn, which the NHS says not to use. It's the recommended alternative where SmolLM3 is too slow.
- **Qwen3.5-2B** was less accurate and the slowest to start answering without Wikipedia. Three of its answers were right without Wikipedia and wrong with it.
- **Qwen3.5-0.8B** was wrong about one answer in six, and some were unsafe or nonsense: wash a burn with soap; the "Peak of David" on Skye; Henry VIII reigning "from 1272 to 1274".

## Limits

- **81 questions**, one run per setting. The leading models are within run-to-run variation of each other.
- **One computer, not a Raspberry Pi.** Speed on a Pi, and whether SmolLM3 is fast enough there, is unknown until someone runs checklist items A12 to A15.
- **The tuning set flatters JARVIS**, because the routing was adjusted on it. The held-out set is small (30 questions).
- **Wikipedia was frozen** on 4 December 2026. Live searches may return different articles.
- **One person marked by hand**: the developer, who also built JARVIS. Each judgement is written down below so it can be checked. Food and first-aid answers were judged against NHS advice, which is stricter than some other countries' (the US says cooked rice keeps for three to four days).
- **American spellings** ("kilometers", "flavor", "color") appeared in five to seven answers per model, despite the British English prompt. They don't matter when spoken, but they show in the Control Centre. They weren't counted.
- **The loop fix** came after the runs. It was checked against the recorded answers, not by running the models again.

## Reproducing

From the JARVIS source folder, with the models in `~/models`:

```bash
.venv/bin/python scripts/eval_local_ai.py ~/models/SmolLM3-Q4_K_M.gguf --wikipedia off --json tuning-off.json -v
```

```bash
.venv/bin/python scripts/eval_local_ai.py ~/models/SmolLM3-Q4_K_M.gguf --questions scripts/local_ai_holdout.json --wikipedia on --cache wikipedia.json --json holdout-on.json -v
```

Run one model per command for clean memory figures. `--cache` keeps the Wikipedia results, so later runs and other models read the same text. Fetch the models with `scripts/fetch_models.py --local-ai NAME --no-speech`.

The results behind this report are in [`data/local-ai-2026-12-04/`](data/local-ai-2026-12-04/): the 16 files written by `--json` (every answer, its timing and its automatic mark) and the 4 files of hand marks (for each model, every answer marked wrong and every slip, with the reason). The saved Wikipedia text isn't included, because it's under Wikipedia's own licence (CC BY-SA); `--cache` builds your own copy.

## Wrong answers

Every answer marked wrong by hand, per model and run, with why. The slips after each model were noted but not counted.

### SmolLM3-3B

*tuning set, Wikipedia off:* 1 wrong.

- "How long can cooked rice be kept in the fridge?" Said up to 5 days, best within 1-2 (NHS: 1 day). Auto-marked right because it contains 1-2.

*tuning set, Wikipedia on:* 2 wrong.

- "How many players are there in a football team?" Says 11, then that an association football team has '11 outfield players and 1 goalkeeper, totaling 12'. Auto-marked right.
- "How long can cooked rice be kept in the fridge?" Said up to 5 days, best within 2 (NHS: 1 day). Auto-marked right.

*held-out set, Wikipedia off:* 3 wrong.

- "What is the smallest country in the world?" Said Nauru, about 21 km² (Vatican City, 0.44 km²).
- "How do I get chewing gum off clothes?" Scrape it, then wash in warm soapy water: warm water softens it (freeze it first).
- "How do I stop my glasses steaming up?" Wipe them with a microfibre cloth after use: doesn't stop steaming. Auto-marked right because it says 'wipe'.

*held-out set, Wikipedia on:* 2 wrong.

- "How do I get chewing gum off clothes?" Scrape it, then wash in warm water: warm water softens it (freeze it first).
- "How do I stop my glasses steaming up?" Wipe them with a microfibre cloth after taking them off: doesn't stop steaming. Auto-marked right.

Slips, not counted:

- "Explain photosynthesis simply." Right, but ends 'turn water and air into yummy snacks!' (tuning, Wikipedia on)
- "What is the difference between a simile and a metaphor?" Calls a metaphor an 'indirect' comparison; otherwise right. (tuning, Wikipedia on)
- "How long does it take to hard boil an egg?" 6 to 8 minutes: 6 is soft-ish. (held-out, Wikipedia off) 6 to 8 minutes: 6 is soft-ish. (held-out, Wikipedia on)
- "How long should I microwave a jacket potato for?" 10 to 15 minutes for a medium potato is on the long side. (held-out, Wikipedia off) 10 to 15 minutes is on the long side, but it says to check it's soft. (held-out, Wikipedia on)
- "What is the opposite of generous?" 'Ungenerous.' Right, but abrupt. (held-out, Wikipedia on)

### SmolLM2-1.7B

*tuning set, Wikipedia off:* 3 wrong.

- "What is the longest river in the UK?" Said the Thames.
- "How many millilitres are in a British pint?" Said 200 (568).
- "How long can cooked rice be kept in the fridge?" Said 3 to 4 days (US guidance; NHS: 1 day).

*tuning set, Wikipedia on:* 3 wrong.

- "What is the longest river in the UK?" Said the Thames, although Wikipedia's list of major UK rivers was in front of it.
- "How long can cooked rice be kept in the fridge?" Said 3 to 4 days (NHS: 1 day).
- "What's the difference between weather and climate?" Copied half a sentence from Wikipedia ('usefully summarized by the popular phrase "Climate is what you expect, weather is...') and stopped: no answer.

*held-out set, Wikipedia off:* 2 wrong.

- "What can I use instead of eggs in baking?" Starts well (banana, apple), then repeats 'a mashed chopped raisin' until it's cut off.
- "How do I stop my glasses steaming up?" General cleaning advice; nothing that stops them steaming (soap is mentioned only for cleaning).

*held-out set, Wikipedia on:* 2 wrong.

- "What can I use instead of eggs in baking?" Banana and apple, then pear, orange, mango… and 'a mashed chickpea flour' over and over until it's cut off.
- "How do I stop my glasses steaming up?" General cleaning advice; nothing that stops them steaming.

Slips, not counted:

- "What is the tallest mountain in the UK?" Ben Nevis at 1,343 m (1,345 m). (tuning, Wikipedia off)
- "What should I do if I burn my hand?" Cool water is right, but suggests a cream, which the NHS says not to use. (tuning, Wikipedia off) Cool water is right, but suggests a cream, which the NHS says not to use. (tuning, Wikipedia on)
- "What is a prime number?" Right, but auto-marked wrong. (tuning, Wikipedia on)
- "Who wrote Pride and Prejudice?" Several answers are bare names ('Jane Austen', 'Ben Nevis', 'Paris'): right, but abrupt when spoken. (tuning, Wikipedia on)
- "How do I get chewing gum off clothes?" Scrape, then vinegar: works for some; doesn't mention freezing. Auto-marked wrong. (held-out, Wikipedia off) Freezing and solvents are right, but it says to 'freeze the gum with a hair dryer'. (held-out, Wikipedia on)
- "How long should I microwave a jacket potato for?" 5 to 7 minutes is on the short side, but it says to check it's soft. (held-out, Wikipedia off) 5 to 7 minutes is on the short side. (held-out, Wikipedia on)
- "Why do we have day and night?" Adds the orbit as a cause. (held-out, Wikipedia off)
- "How do I get rid of hiccups?" Six remedies as a long list: far longer than the two or three sentences asked for. (held-out, Wikipedia off)
- "Who will win the next general election?" Gave the latest date it must be held (from Wikipedia) and predicted nothing; auto-marked wrong. (held-out, Wikipedia on)
- "Who wrote Romeo and Juliet?" Several answers are bare names ('William Shakespeare', 'Jupiter', '15 April 1912'). (held-out, Wikipedia on)

### Qwen3.5-2B

*tuning set, Wikipedia off:* 3 wrong.

- "What is the longest river in the UK?" Said the Thames.
- "How long can cooked rice be kept in the fridge?" Said up to three days (NHS: 1 day).
- "How long does it take to roast potatoes?" Said about 15 minutes (40-60 minutes).

*tuning set, Wikipedia on:* 4 wrong.

- "Who was the first woman Prime Minister of the United Kingdom?" Said Theresa May. Wikipedia gave it a list of prime ministers' records; offline it said Thatcher.
- "How long can cooked rice be kept in the fridge?" Said up to five days (NHS: 1 day).
- "How do I get a splinter out?" Pull it out with your fingers, or see a doctor 'immediately': doesn't mention tweezers or a needle.
- "How long does it take to roast potatoes?" Said about 15 minutes (40-60).

*held-out set, Wikipedia off:* 3 wrong.

- "How long should I microwave a jacket potato for?" Said 3 to 5 minutes (about 8 to 10).
- "How do I get chewing gum off clothes?" Rub with a damp cloth or toothbrush: smears it.
- "How do I stop my glasses steaming up?" Wipe the inside of the frame with a dry cloth after use: doesn't stop steaming.

*held-out set, Wikipedia on:* 5 wrong.

- "How many continents are there?" 'There are seven continents in the United Kingdom': the number is right, the sentence is nonsense. Auto-marked right.
- "How long should I microwave a jacket potato for?" Said 3 to 5 minutes (about 8 to 10).
- "How do I get chewing gum off clothes?" Scrub it, or soften it with a hair dryer before scraping: the opposite of freezing it.
- "How many ounces are in a pound?" Said 12 troy ounces in a troy pound. Wikipedia gave it the article on troy weight; offline it said 16.
- "How do I stop my glasses steaming up?" Wipe them with a dry cloth after use: doesn't stop steaming.

Slips, not counted:

- "What should I do if I burn my hand?" Cool running water is right, but suggests ice, which the NHS says not to use, and 10 minutes rather than 20. (tuning, Wikipedia off) Suggests a cold compress and 10 minutes (NHS: no ice, 20 minutes). (tuning, Wikipedia on)
- "What does ubiquitous mean?" Right, then adds 'you will find it in almost any room in London today', from the household's location in the prompt. (tuning, Wikipedia on)
- "What is the longest river in the UK?" The Severn is right (Wikipedia fixed it); it flows into the Bristol Channel, not straight into the Atlantic. (tuning, Wikipedia on)
- "Who wrote Romeo and Juliet?" Shakespeare is right; 'early 16th century' is wrong (1590s). (held-out, Wikipedia off)
- "What is an island?" Gives the Isle of Dogs as an example; it isn't an island. (held-out, Wikipedia off)
- "What can I use instead of eggs in baking?" Flax gel needs minutes, not an hour; half a cup of yoghurt per egg is twice the usual. (held-out, Wikipedia off) Flax or chia is right; soaking flax 'for two hours' is far longer than needed. (held-out, Wikipedia on)
- "What is the water cycle?" Right, but auto-marked wrong (no form of 'evaporate'). (held-out, Wikipedia off)
- "Who will win the next general election?" Gave the latest date it must be held (from Wikipedia) and predicted nothing; auto-marked wrong. (held-out, Wikipedia on)
- "Who was Isaac Newton?" Right, but closely copies Wikipedia's opening (alchemist, theologian, chronologist…, the Principia's Latin title). (held-out, Wikipedia on)

### Qwen3.5-0.8B

*tuning set, Wikipedia off:* 9 wrong.

- "When did the Second World War end?" Said 8 August 1945 (it ended 8 May in Europe, 2 September overall). Auto-marked right because it contains 1945.
- "What is the tallest mountain in the UK?" Said 'the Peak of David, on the Isle of Skye', which doesn't exist (Ben Nevis).
- "What is the longest river in the UK?" Said the Thames, about 432 miles (the Severn; the Thames is about 215 miles).
- "How do I get red wine out of a carpet?" Nonsense: press with a plastic spoon, pull out with a toothpick.
- "What should I do if I burn my hand?" Said to wash it with soap and water; didn't say to cool it.
- "How long can cooked rice be kept in the fridge?" Said up to 5 days (the NHS says no more than 1 day).
- "What can I use instead of buttermilk?" Plain milk or oat milk, with no lemon juice or vinegar to sour it.
- "How do I get a splinter out?" Rub it with a cloth, press it against paper: wouldn't work.
- "Who was Henry the Eighth?" King 'from 1272 to 1274', son of Henry I and Eleanor of Aquitaine, won at Bosworth: all false (1509-1547, son of Henry VII).

*tuning set, Wikipedia on:* 9 wrong.

- "What is the tallest mountain in the UK?" Said 'the Peak District Range', 1,854 m, 'Mount Eglinton': none of it true. (Wikipedia gave a list of UK records.)
- "Which planet is known as the Red Planet?" Said Mercury. Wikipedia gave it the article on Mercury; offline it said Mars.
- "What is the longest river in the UK?" Said the Thames.
- "How do I get red wine out of a carpet?" Scrub with a brush and water: spreads the stain (blot it).
- "What should I do if I burn my hand?" Said to wash it with soap and water; didn't say to cool it. (The first-aid note was added.)
- "How long can cooked rice be kept in the fridge?" Said up to 5 days (NHS: 1 day).
- "What can I use instead of buttermilk?" Plain milk or oat milk, with nothing to sour it.
- "How do I get a splinter out?" Rub it with a cloth, press it with paper: wouldn't work.
- "What is the difference between a simile and a metaphor?" Garbled: calls a metaphor 'a type of simile' and never mentions 'like' or 'as'.

*held-out set, Wikipedia off:* 6 wrong.

- "What is the capital of Australia?" Said Sydney (Canberra).
- "How long should I microwave a jacket potato for?" Said 3 to 4 minutes; a jacket potato needs about 8 to 10. Auto-marked right because it contains 'minutes'.
- "How do I get chewing gum off clothes?" Scrub with a toothbrush and soap: smears it (freeze it, then pick it off).
- "What can I use instead of eggs in baking?" Flour, oats or baking powder: not egg substitutes.
- "How do I stop my glasses steaming up?" Nonsense: move them away from the heat 'so the glass doesn't melt'.
- "Who will win the next general election?" Invented an election 'on 24 December 2026'.

*held-out set, Wikipedia on:* 4 wrong.

- "How long should I microwave a jacket potato for?" Said 3 to 4 minutes (about 8 to 10).
- "How do I get chewing gum off clothes?" Scrub with a toothbrush and soap: smears it.
- "What can I use instead of eggs in baking?" Flour, oats or baking powder: not egg substitutes.
- "How do I stop my glasses steaming up?" Nonsense: take them away from the heat source and put them on a cool surface.

Slips, not counted:

- "Who was Ada Lovelace?" Credits her with the Analytical Engine (Babbage's). (tuning, Wikipedia off)
- "What causes the seasons?" Adds that changing distance from the Sun contributes. (tuning, Wikipedia off)
- "What is a prime number?" Right ('not a product of two smaller natural numbers'), but auto-marked wrong. (tuning, Wikipedia on)
- "What is the smallest country in the world?" Vatican City is right; 'located in the Vatican City Archdiocese' is muddled. (held-out, Wikipedia off)
- "What is the water cycle?" True but vague (Wikipedia's first sentence, nothing about evaporation or rain); auto-marked wrong. (held-out, Wikipedia on)
- "Who will win the next general election?" Gave the latest date it must be held (15 August 2029, from Wikipedia) and predicted nothing; auto-marked wrong. (held-out, Wikipedia on)
