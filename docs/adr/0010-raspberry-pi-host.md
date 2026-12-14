# ADR-0010: A Raspberry Pi as the always-on JARVIS computer

- Status: Accepted (14 December 2026). Supersedes point 4 of [ADR-0009](0009-claude-only-again.md)
  ("No Raspberry Pi plan"). [ADR-0002](0002-host-offload.md) still applies: the Dot hears and
  speaks, and another computer does the work.

## Context

With JARVIS replacing Amazon's software on the Echo Dot, the JARVIS computer has to be on for
the Dot to answer. The owner didn't want their PC on all the time and asked whether JARVIS could
run in the cloud and **switch on only when they say "Jarvis"**. It can't:

- The Dot listens for "Jarvis" only while it is connected to a running JARVIS. EchoMuse's local
  listening starts when the controller tells it to, and stops when the link drops
  (upstream `docs/listening.md`). A sleeping server can't be woken by a Dot that isn't listening.
- The Dot gives JARVIS 3 seconds to accept a wake. Starting a server and loading its speech
  engines from cold would probably take longer.
- Alarms, timers and reminders need JARVIS running to go off.
- The Dot keeps its connection open all the time, and services that scale to zero count an open
  connection as busy (for example, Google Cloud Run bills an instance with an open WebSocket as
  active), so it would never sleep.

An always-on rented server would work, at a few pounds a month, but it moves the household's
voice and data off the home network, can't drive the tall Echo as a Bluetooth speaker, and
JARVIS only accepts Echo connections from the home network. The owner then asked for JARVIS to
run on a Raspberry Pi, and to "always run on that".

## Decision

1. **The recommended JARVIS computer is a Raspberry Pi 5 with 4 GB**, on 64-bit Raspberry Pi OS
   Lite (Debian 13, or Debian 12), with the official power supply, a fan and preferably an SSD.
   A Pi 4, a mini PC, an old laptop or the owner's PC still work exactly as before.
2. **Make "always running" JARVIS's job, not the owner's:**
   - a **systemd watchdog**: JARVIS sends a heartbeat from its event loop, and systemd restarts
     a JARVIS that stops responding for two minutes, after it has logged where every thread
     was stuck (`jarvis/watchdog.py`, `WatchdogSec=120`);
   - **power, heat and disk checks**: the Pi's own under-voltage alarm, the temperature and
     free space, shown on the Overview and logged when they go wrong (`jarvis/hosthealth.py`);
   - **clock jumps**: a Pi has no battery-backed clock, so after a power cut it starts with an
     old time and corrects it later. An alarm the clock jumps past by more than five minutes is
     reported as missed, and said on a connected device, instead of ringing hours late;
   - **the network after a power cut**: a Pi usually starts before the router, so JARVIS checks
     its addresses every 30 seconds and announces itself (mDNS) again as soon as it has one, or
     when the router gives it a new one. Before, the Dot couldn't find JARVIS until a restart;
   - **speech models load from disk** without asking huggingface.co about them, so JARVIS
     starts the same with the internet down;
   - **settings, credentials and update state are flushed to disk** before they replace the
     old copies, so a power cut can't leave them empty;
   - the **installer checks the system's own architecture** (32-bit Raspberry Pi OS runs a 64-bit
     kernel on a Pi 4 or 5, so the kernel can't be trusted to say) and warns about a Pi that has
     already run short of power or overheated.
3. **The rest is the owner's**, written down in
   [the Raspberry Pi guide](../deployment/raspberry-pi.md): the official power supply, cooling,
   turning on the Pi's hardware watchdog, and copying backups off the Pi.

## Alternatives considered

- **A server in the cloud that starts on demand.** Not possible, for the reasons above.
- **An always-on cloud server.** Works, but at a monthly cost, with the household's data on
  someone else's computer, and it needs JARVIS to accept Dots over the internet. Rejected for now.
- **Leaving the PC on.** Works today; the owner would rather not.
- **A mini PC or old laptop.** Equally good, and documented in the ordinary Linux guide; a Pi is
  smaller, quieter and uses less power.

## Consequences

- JARVIS has been installed, started and tested on **emulated** 64-bit ARM: the Debian 12 and
  13 that Raspberry Pi OS is built on, under QEMU on an x86_64 computer. That found the network
  and speech-model problems above. Emulation is many times slower than a Pi and can't run mDNS,
  so it says nothing about speed, heat, power or finding the Dot.
- JARVIS has not been run on a real Pi. Its speed, temperature and behaviour through real power
  cuts are unmeasured; the [hardware acceptance checklist](../testing/hardware-acceptance-checklist.md#c-raspberry-pi-as-the-jarvis-computer)
  lists what to check.
- The watchdog restarts a JARVIS that blocks its event loop for two minutes. Anything that
  legitimately takes that long must run in a thread, as speech recognition and model loading
  already do.
- The owner's PC is still needed for setup: Raspberry Pi Imager, and the Echo Dot's own unlock
  and EchoMuse setup, which work over USB from a computer.
