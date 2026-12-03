# ADR-0002: Heavy processing runs on an existing computer ("JARVIS host")

- Status: Accepted
## Decision
Speech recognition, speech synthesis, wake-word scoring (v0.1), Claude calls, storage,
scheduling and the dashboard run in `jarvisd` on an existing always-on computer. The Echo
streams audio only after it is unmuted and the host decides when it is listening.
## Why
512 MB RAM and four Cortex-A53 cores are fully used by the device audio pipeline; no
published benchmark shows Whisper-class ASR running acceptably alongside it. The brief allows
off-loading when hardware cannot cope, and the £0 budget rules out new hardware.
## Consequences
The Dot needs the host to be powered on for anything beyond its own LED/mute behaviour.
Alarms and timers live on the host and play through the Dot; if the host is down, the Dot
shows its "link down" ring colour.
