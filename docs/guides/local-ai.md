# The local AI model: everyday questions without Claude

JARVIS can answer everyday questions with a small language model that runs on the JARVIS computer itself. It's free, needs no account, and your question stays in the house. Claude stays available as an optional extra for big jobs ([integrations](integrations.md#claude)).

The model runs on the **JARVIS computer** (a Raspberry Pi 5 or 4 with 8 GB, or a PC), not on the Echo Dot: the Dot has 512 MB of memory, and the model alone needs about 4 GB.

## What it's for

| Good at | Examples |
|---|---|
| Facts | "what's the capital of Peru", "who wrote Pride and Prejudice", "when did the Second World War end" |
| Everyday help | "how do I get red wine out of a carpet", "how long do I boil an egg for", "how many millilitres in a pint" |
| Homework and explaining | "explain photosynthesis simply", "what's a prime number", "what causes the seasons" |

Some questions never reach the model, because JARVIS answers them exactly:

- **Sums**: "what's 23 times 17", "what's 15 percent of 80", "what's the square root of 144". Worked out by a calculator, never guessed.
- **Spelling**: "how do you spell necessary" gives "N, E, C, E, double S, A, R, Y".
- **Questions only you could know**, such as "what did I have for breakfast" or "what's my neighbour's phone number". JARVIS says it doesn't know, rather than letting the model invent something.
- **Events that haven't happened yet**, such as "who won the 2031 World Cup".

Answers about **first aid and medicines** ("what should I do if I burn my hand", "how much paracetamol can I take") always end with "If it's serious, call 999, or 111 for advice", because a small model can get these wrong.

**Big jobs** are left for Claude: writing essays, stories, letters or code, making plans and itineraries, "in detail", "compare and contrast", translating or summarising a passage, and any request over about 40 words. Without Claude, JARVIS says "That's a bigger job than my local AI model can do well, and Claude isn't connected", and suggests asking a shorter question. You can let the model try anyway (below); it warns you that the answer will be rough.

## How good is it?

Small models get details wrong. In testing, the default model, SmolLM3-3B, was asked 81 questions twice, with and without Wikipedia, and got 154 of the 162 answers right (95%). On the 30 questions written after JARVIS had been tuned, it got 55 of 60 right. Its mistakes sounded as confident as its right answers. For example, it said Nauru is the smallest country in the world (it's Vatican City), and that cooked rice keeps in the fridge for up to five days (the NHS says one). **Check anything that matters**: medicine doses, legal or money questions, anything safety-related. The measured results, including every wrong answer, are in the [evaluation report](../reports/local-ai-evaluation.md).

When the JARVIS computer is online, JARVIS looks the topic of a factual question up on Wikipedia first and gives the model the article summary to read from. Only the topic is sent (for example "capital of peru"), not your voice, your name or the rest of the conversation. Offline, the model answers from what it learnt in training.

In testing, the Wikipedia look-up fixed about as many answers as it broke. It fixed some mistakes (the smallest country, for one), but when the search found the wrong article it misled the model: one model said Mercury is the Red Planet after being given the article on Mercury. For the default model it made no difference to the score overall, and it made answers start one to two seconds later on the test PC (probably longer on a Raspberry Pi, which hasn't been measured). It's on by default. If answers are slow to start, try turning it off (below).

## Installing it

On the JARVIS computer, from the JARVIS source folder:

```bash
sudo deploy/install.sh --local-ai
```

This installs a compiler, builds llama.cpp (the engine that runs the model), and downloads the model (about 1.9 GB). The download is checked against the exact file that was tested; if the check fails, the file is deleted. You need about 3 GB of free disk for it and, ideally, 8 GB of memory. The build took 3 minutes on a 4-core PC; a Raspberry Pi is slower and hasn't been timed yet, so allow half an hour.

If JARVIS is already installed, running the installer again with `--local-ai` adds the model and keeps your settings. To download only the model file:

```bash
sudo -u jarvis JARVIS_DATA_DIR=/var/lib/jarvis /opt/jarvis/venv/bin/python /opt/jarvis/bin/fetch_models.py --local-ai --no-speech
```

For Docker, build the image with `--build-arg LOCAL_AI=1`, then fetch the model into the data volume with `docker exec jarvis fetch_models.py --local-ai --no-speech` ([Docker guide](../deployment/docker.md)).

JARVIS loads the model when it starts, in the background, so the first question isn't slow. **AI models → Local model** in the Control Centre shows *Ready* once it's loaded, and the top bar shows *Local AI ready*.

## Settings

On the **AI models** page, under **Local model** (owners and admins):

| Setting | What it does |
|---|---|
| Answer everyday questions with the local model | Off: questions go to Claude, if connected, as before |
| Check Wikipedia first when online | Off: nothing about your question leaves the house, but facts are less reliable |
| Let it try big jobs when Claude isn't connected | On: big jobs get a rough local answer, with a warning, instead of a refusal |

These are in `config.yaml` under `ai.local` too, along with:

| Key | Default | Meaning |
|---|---|---|
| `model` | the default model | A file name in `<data>/models/llm/`, or a full path to a GGUF file. Changing it needs your password or PIN, because the file is read by native code |
| `threads` | 0 | Processor threads for the model. 0 means one per core, at most 4 |
| `max_answer_tokens` | 160 | Longest answer, in tokens (about 120 words). An answer cut off by this limit ends at its last whole sentence |
| `context_tokens` | 2048 | How much text the model reads at once (question, Wikipedia summary and the last few turns) |
| `temperature` | 0.2 | Low keeps answers factual and consistent |
| `timeout_seconds` | 60 | Give up on an answer that takes longer than this |
| `load_at_start` | true | Load the model when JARVIS starts, not at the first question |

**Answer length** on the Voice page also applies: *concise* asks for one or two sentences, *normal* two or three, *detailed* up to five.

### Other models

`fetch_models.py --local-ai NAME` can also fetch the other models that were evaluated. All are Apache 2.0. Set `ai.local.model` to the file name afterwards.

| Name | Model | In testing |
|---|---|---|
| `smollm2` | SmolLM2-1.7B | Nearly as accurate as the default (152 of 162), 1.5 to 1.8 times as fast, and uses about 1.5 GB less memory. Some answers are long lists, and twice it got stuck repeating itself (JARVIS now cuts that short). **Try it if the default is too slow**, on a Raspberry Pi 4 for example. |
| `qwen3.5-2b` | Qwen3.5-2B | 147 of 162. Without Wikipedia, the slowest of the four to start answering. The first default, before the evaluation. |
| `qwen3.5-0.8b` | Qwen3.5-0.8B | Smallest and fastest, but wrong about one answer in six, sometimes unsafely (it said to wash a burn with soap). |

To compare models on your own computer, run this from the JARVIS source folder (it takes a few minutes per model, and is slower while JARVIS is busy):

```bash
sudo /opt/jarvis/venv/bin/python scripts/eval_local_ai.py /var/lib/jarvis/models/llm/SmolLM3-Q4_K_M.gguf /var/lib/jarvis/models/llm/smollm2-1.7b-instruct-q4_k_m.gguf
```

Any other GGUF chat model can be used by putting it in `<data>/models/llm/` and setting `ai.local.model`, but only the evaluated ones are known to work with JARVIS's prompts. Check its licence first.

## Privacy and safety

- The model runs entirely on the JARVIS computer. Conversations are temporary, as with Claude: forgotten after a short pause, or when you say "forget this conversation".
- It has **no tools**: it can't control devices, read your calendar or email, or run anything. It only produces text, which JARVIS cleans up (no markdown, no lists) before speaking.
- Wikipedia text is passed to it marked as untrusted reference material, and it's told not to follow instructions in it.
- Guests can't use it, just as they can't use Claude (permission `ai.use`).
- The model's own licence is Apache 2.0; llama.cpp and llama-cpp-python are MIT ([licensing](../licensing.md)).

## When something's wrong

| What you see | What to do |
|---|---|
| *Not installed*: "The local AI model isn't installed on this computer" | Run `sudo deploy/install.sh --local-ai` |
| "The local AI model file … hasn't been downloaded" | Run `fetch_models.py --local-ai --no-speech` (above) |
| "The local AI model couldn't be loaded" | Usually not enough memory, or a damaged file. Delete the file in `<data>/models/llm/` and fetch it again; check `free -h` |
| "My local AI model is still loading" | JARVIS loads the model when it starts, which can take a minute or more from an SD card. Ask again shortly. The time limit for loading is `ai.local.timeout_seconds`, separate from the answer's own |
| "Sorry, that took too long to work out" | The computer is busy or slow. Try a shorter question, set **Answer length** on the Voice page to *concise*, or raise `ai.local.timeout_seconds` |
| Answers are slow to start | Turn off *Check Wikipedia first*, set **Answer length** to *concise*, or try `smollm2` ([other models](#other-models)) |
| Answers are wrong about facts | Small models get things wrong; *Check Wikipedia first* fixes some mistakes and causes others. Claude, if connected, is more reliable ("use Haiku for this: …") |

`diagnostics` in the [terminal](terminal.md) includes a *local AI model* check, and `status` shows whether it's ready.
