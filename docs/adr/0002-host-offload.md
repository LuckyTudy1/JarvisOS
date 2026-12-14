# ADR-0002: Heavy processing runs on an existing computer ("JARVIS host")

- Status: Accepted
## Decision
Speech recognition, speech synthesis, wake-word scoring (v0.1), Claude calls, storage,
scheduling and the dashboard run in `jarvisd` on an existing always-on computer. The Echo
streams audio only after it is unmuted and the host decides when it is listening.

*Update, 14 December 2026:* wake-word scoring has moved onto the Dot (EchoMuse's private
listening, the default). The Dot sends no audio until it hears "Jarvis", then only until the
end of the request. Everything else in this decision stands: the Dot can't hold speech
recognition, speech synthesis or the rest of `jarvisd` (590–680 MB with the speech engines, in
the [benchmarks](../reports/benchmark-report.md)).

*Update, 14 December 2026:* the owner asked for JARVIS to run on a Raspberry Pi, as the always-on JARVIS
computer, so their PC can be off ([ADR-0010](0010-raspberry-pi-host.md)). The split above is
unchanged; the "existing computer" may now be a new Pi.
## Why
512 MB RAM and four Cortex-A53 cores are fully used by the device audio pipeline; no
published benchmark shows Whisper-class ASR running acceptably alongside it. The brief allows
off-loading when hardware cannot cope, and the £0 budget rules out new hardware.
## Consequences
The Dot needs the host to be powered on for anything beyond its own LED/mute behaviour.
Alarms and timers live on the host and play through the Dot; if the host is down, the Dot
shows its "link down" ring colour.
