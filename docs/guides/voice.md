# Talking to JARVIS, and training it to understand you

## How a voice request works

1. **Wake word.** An Echo Dot listens for "Jarvis" itself and sends no audio until it hears it. For a `jarvis-device` microphone, openWakeWord on the JARVIS computer listens to its stream. Both use the stock `hey_jarvis` model. In testing with synthetic speech it fired on "Jarvis" alone as well as on "Hey Jarvis" ([speech engine research](../research/speech-engines.md)), but how well it works in a real room hasn't been measured. A chime plays and the light ring shows *listening*.
2. **Listening.** Voice activity detection decides when you've stopped speaking (at most 12 seconds).
3. **Recognition.** faster-whisper turns the speech into text on the JARVIS computer. Audio is never written to disk, unless you turn on *Save voice training recordings*.
4. **Understanding.** A built-in parser handles everyday commands, sums and spellings with no internet and no Claude. Anything else is a question for Claude, if you've connected it ([integrations](integrations.md#claude)). While JARVIS works it out, the light ring pulses purple.
5. **Reply.** Piper speaks in a British voice (`en_GB-alan-medium`). Long Claude answers are spoken sentence by sentence as they arrive.

Say "Jarvis" again, or press the action button, while it's speaking to interrupt it. The microphone mute button on an Echo Dot or `jarvis-device` is respected: while muted, JARVIS ignores the wake word and the light ring shows the muted colour.

## Things to say

These work without Claude or the internet unless marked.

| Kind | Examples |
|---|---|
| Interrupting | "Jarvis, stop", "be quiet", "cancel that", "repeat that" |
| Help | "what can you do" |
| Timers | "Jarvis, set a timer for ten minutes", "how long is left on the timer", "cancel the pasta timer" |
| Alarms | "wake me up at half past six", "set an alarm for 7am on weekdays", "snooze", "stop" |
| Reminders | "remind me to put the bins out at eight" |
| Time and date | "what time is it", "what's the date" |
| Weather (internet) | "what's the weather like tomorrow", "will it rain today" |
| News (internet) | "what's the news", "technology headlines" |
| Sums and spelling | "what's 23 times 17", "what's 15 percent of 80", "how do you spell necessary" |
| Look-ups (internet) | "look up the Battle of Hastings"; without Claude, also "who was Ada Lovelace", "what is a quasar" |
| Music | "play Radio 4" (internet), "play some jazz" (internet radio by default, or your own music files), "stop the music", "volume 5" |
| Smart home (Home Assistant) | "turn off the kitchen lights" |
| Your routines | whatever phrase you gave a routine, such as "good night"; "what routines do I have", "turn off the movie time routine", "turn it back on" with "turn on the movie time routine" |
| Quiet mode | "quiet mode", "turn off quiet mode", "is quiet mode on". Until 07:00 (`voice.quiet_until`): no chimes, softer speech, no routine announcements. Alarms and timers still ring. "Goodnight" turns it on too |
| Conversations | "forget this conversation", "remember that the spare key is under the plant pot", "what have you saved" |
| Claude (needs a key) | any other question; "use Sonnet for this: plan a week of dinners"; "think hard about…"; "what model are you using" |
| Training | "start voice training", "stop voice training" |

JARVIS never asks for a password, and won't remember passwords, PINs or card numbers.

## Voice training

Training does **not** retrain the speech model. Nothing that small can, and JARVIS doesn't pretend otherwise. It improves recognition in three honest ways:

- **Corrections** rewrite things the recogniser keeps getting wrong ("jervis" becomes "Jarvis") before JARVIS works out what you meant.
- **Vocabulary** gives the recogniser names and words to expect: people, rooms, radio stations.
- **Measurement** records whether each recognition was right, so you can see accuracy (word error rate) change over time.

### Training by voice

A new installation starts in training mode: every device's light ring pulses slowly in white, and the first time you say "Jarvis" it explains what to do. Once someone finishes or stops training, it never starts by itself again. To train later, say "Jarvis, start voice training".

1. Say **"Jarvis"**, then a sentence. The Voice page's **Test phrases** card has ones that cover numbers, times and common commands.
2. JARVIS reads back what it heard: *"Did you say: …?"* Nothing you say during training is carried out.
3. Say **yes** (it replies "Okay, speech recognition updated") or **no** ("Sorry, what did you say?"). After a no, say the sentence again, without "Jarvis". After three tries it suggests correcting it on the Voice page.
4. Repeat from step 1 for as long as you like. Say "Jarvis, stop voice training" to finish. You can come back to it at any time, and earlier examples are kept. Five or more examples count as having completed training.

When training is off, JARVIS doesn't confirm every request. It asks "Did you say…?" only when recognition confidence is low: below 0.35 by default, which you can change with `config set voice.clarify_below_confidence 0.5` in the [terminal](terminal.md).

### Training in the Control Centre

The **Voice** page shows how many examples were right first time and how many were misheard, the accuracy and word error rate, and, separately, the accuracy on the **Test phrases** (JARVIS spots when a sentence you confirmed is one of them). Owners and admins also see the words it most often mishears. There you can:

- add **corrections** ("heard" → "should be") and **vocabulary** words;
- type the right words for an example JARVIS got wrong (owners and admins only, because examples hold what was said);
- upload a short WAV file to see what it recognises. The file is discarded afterwards.

To start again, delete *Voice training examples, corrections and vocabulary* in Settings → Privacy & data.

## Voice settings

On the **Voice** page:

| Setting | What it does |
|---|---|
| Wake engine, sensitivity threshold, frames needed in a row | Higher thresholds and more frames mean fewer false wakes but a less eager response |
| Noise reduction before recognition | Cleans the audio before Whisper hears it |
| End of speech after … ms | How long a pause ends your request |
| Answer length, personality | Concise / normal / detailed; professional, professional with dry wit, or friendly |
| Speaking speed, pitch, speech volume | Piper's speed; pitch up to ±6 semitones (Piper only, by stretching and resampling, so the voice character changes a little at the extremes); loudness of speech relative to music and chimes |
| Keep listening for a follow-up | Keep the microphone open for a few seconds after a reply |
| Chimes | Sounds for wake, confirmation and errors |
| Keep training recordings | Off by default; see Privacy below |

Some settings are only in the configuration. Change them with the [terminal](terminal.md)'s `config set`, or in `/etc/jarvis/jarvisd.env` as `JARVIS__SECTION__KEY=value`:

| Setting | Example |
|---|---|
| Speech recognition model | `config set voice.asr.model tiny.en`. `base.en` (default) is more accurate; `tiny.en` is faster and uses about 90 MB less memory ([benchmarks](../reports/benchmark-report.md)). Fetch a new model first; see [linux-host.md](../deployment/linux-host.md#settings). |
| A custom wake-word model | `config set voice.wake.model /var/lib/jarvis/models/my_wake.onnx` (openWakeWord documents how to train one) |

## Privacy

- Audio is processed in memory and thrown away.
- An Echo Dot sends no audio until it hears "Jarvis", then only until you stop speaking ([what the Dot becomes](../deployment/echo-dot-2.md#what-the-dot-becomes)). A false wake sends a few seconds you didn't mean to. A `jarvis-device` microphone sends its audio to the JARVIS computer all the time, over your home network, so that JARVIS can listen for the wake word.
- What was recognised, and JARVIS's spoken replies, are visible in the Control Centre only to owners and admins.
- Voice is never treated as proof of who is speaking. Anyone near a microphone gets the limited voice permissions: no private data, settings or approvals. See the [security and privacy review](../reports/security-privacy-review.md).
