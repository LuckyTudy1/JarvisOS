# Operating-system foundation comparison (Phase 0)

*Researched 3 December 2026. Sources are the projects' own public repositories and
documentation; nothing in this table was verified on a physical Echo Dot by the JARVIS
project. Re-check each project before deployment: several of them release weekly.*

## Target device

| Item | Value | Source |
|---|---|---|
| Product | Amazon Echo Dot (2nd Generation), 2016 | — |
| Codename | `biscuit` (fastboot product `BISCUIT`) | LibreEcho install guide, firebreak |
| Model number | **RS03QR** (confirmed by the postmarketOS port's prerequisites) | pmaports-biscuit |
| SoC | MediaTek MT8163, 4× Cortex-A53 | TECHO5 `docs/hardware.md` |
| RAM | 512 MB (`MemTotal` ≈ 489 MB measured by TECHO5 on a bench unit) | TECHO5 |
| Storage | 4 GB eMMC | TECHO5 |
| Stock kernel | 3.18.19 (Fire OS 6 is 32-bit ARM; Fire OS 5 is AArch64) | TECHO5 |

How to verify *your* unit before deployment is described in
[`docs/deployment/echo-dot-2.md`](../deployment/echo-dot-2.md): the label under the base, the
Alexa app's device page, and the fastboot product name `BISCUIT` that the upstream tools check
before they change anything. (A stock Echo doesn't offer `adb`.)

## Candidate foundations

| Criterion | **EchoMuse + emOS** | **LibreEcho** | **TECHO5 Dot** | **postmarketOS (pmaports-biscuit)** |
|---|---|---|---|---|
| Echo Dot 2 status | Primary, field-tested target ("only the Echo Dot 2nd gen works today" in one README revision) | Supported but "newer and has had less field testing than the Echo" | Supported; author runs it daily on three units | Experimental; developed on two units |
| Kernel | Device's own vendor 3.18 kernel (from the user's `boot_a`) | Standalone Linux 6.1 | Vendor kernel rebuilt from Amazon GPL source, 48 backported security fixes | Mainline-based 7.0-rc6 with 109 patches |
| Userspace | Static C `init` (~4.5k lines) + busybox; no Android | Own distribution | Alpine Linux, 49 MB rootfs | Full postmarketOS (Alpine) |
| Microphones | All mics; AEC, beamforming, VAD on device | Yes (wake word local) | All 7 mics averaged + AEC | 7 mics, beamforming, AEC |
| Speaker | Yes, with ducking and a separate music plane | Yes, per-model tuning | Yes | Yes (flat without the unit's correction curve) |
| LED ring | Yes, device-rendered animations driven by the controller | Not detailed | Yes, effects set from Home Assistant | Yes |
| Buttons / mute | All four; mute is device-sovereign | Action and volume documented | All four; mute is the hardware mute line | All four, with mute LED |
| Wi-Fi | Yes, **WPA2 only** on Fire OS 6 kernels (no WPA3) | Yes | Yes | 2.4 + 5 GHz |
| Bluetooth | BLE proxy only | Yes | Speaker mode, BLE proxy | A2DP, partial HFP |
| Wake word | openWakeWord, on device (optional) or on the controller | Local; ships a **non-commercial** model | microWakeWord on device, incl. a community "Jarvis" model | On device |
| Integration surface | **Documented, MIT-licensed device↔controller wire contract** (WebSocket `/control` JSON + `/data` binary, mDNS `_emcontroller._tcp`, token auth, capability negotiation) | ESPHome native API satellite | ESPHome native API (no documented third-party controller API) | Whatever you install (full distro) |
| Updates | A/B emOS with confirmation and automatic restore after three unconfirmed boots | Signed generations, previous kept until confirmed | ed25519-signed A/B rootfs, trial boot, rescue after five bad boots | apk packages |
| Recovery | Escrowed copy of the original `boot_a`; `dd` restore in ~10 s; TWRP reachable | Return-to-stock guide (leaves bootloader unlocked) | Fire OS and TWRP remain on device; rescue environment | "Restoring Fire OS has not been fully tested" |
| RAM / storage | Not published | Not published | ~445 MB of 481 MB free with everything running | Not published |
| Security posture | Zero listening sockets; device dials out; optional TLS + token | Signed updates; SSH off by default | Signed updates; SSH keys-only, off by default | General-purpose distro |
| Licence | MIT (busybox GPL-2.0, wpa_supplicant BSD) | MIT | MIT (kernel patches GPL-2.0) | Various (GPL kernel) |
| Unlock prerequisite | firebreak (amonet bootrom exploit, USB only) | Amonet archive (USB only on the Dot) | Already-unlocked device (amonet) | amonet-biscuit v2 |

### Home Assistant and Wyoming

- **Home Assistant** is not an Echo foundation; it is the automation platform the three
  firmware projects were designed to serve. JARVIS uses it as an *optional* smart-home
  integration (REST API), not as the voice brain.
- **Wyoming** (OHF-Voice/wyoming) is a JSONL + binary-payload protocol for voice services.
  It "has no authentication or encryption, by design". JARVIS implements a Wyoming client so
  that speech recognition, speech synthesis and wake-word detection can be off-loaded to the
  maintained `wyoming-faster-whisper`, `wyoming-piper` and `wyoming-openwakeword` servers on
  any machine on the home network. None of the Echo foundations above expose Wyoming.

## Decision

**JARVIS OS v0.x uses EchoMuse's emOS + device firmware as the Echo Dot's device operating
environment, and the JARVIS backend implements the EchoMuse device↔controller wire contract
itself** (the "Echo Link" adapter). See [ADR-0001](../adr/0001-device-foundation.md).

Reasons, in order of weight:

1. **It is the only candidate with a documented, licence-compatible protocol a third-party
   brain can implement.** LibreEcho and TECHO5 Dot both present the Echo to Home Assistant as
   an ESPHome device; replacing Home Assistant as the voice brain would mean re-implementing
   the ESPHome native API (protobuf + Noise encryption) against undocumented device
   behaviour. EchoMuse's contract is written for exactly the split JARVIS needs and
   negotiates features by capability rather than by version.
2. **The Echo Dot 2 is its primary, most field-tested target**, and all four buttons, the
   LED ring, the mute line, the microphones (with AEC/beamforming) and the speaker work.
3. **Lowest footprint on 512 MB RAM** (busybox + one Go daemon, no Android, no Python on the
   device).
4. **Best-documented recovery path**: an escrowed copy of the user's original boot image and
   an automatic restore after three unconfirmed boots.
5. **Privacy fits the brief**: the device has no listening sockets; it only dials out to its
   controller on the home network.

Accepted trade-offs (recorded as risks in the ADR):

- The vendor 3.18 kernel is old and unpatched upstream; the device must stay on a trusted
  home network and never be exposed to the internet. LibreEcho's 6.1 kernel or the
  postmarketOS port are the documented migration paths if this becomes unacceptable.
- WPA2 only.
- The wire contract has no version field and can change; JARVIS pins the revision it was
  written against (EchoMuse commit `044c34f`, 3 Dec 2026; re-checked against `45263e3`, 14 Dec 2026) and degrades by capability.
- Device-firmware and emOS updates are delivered by EchoMuse's own controller. JARVIS v0.1
  does not re-implement them (see `ROADMAP.md`).
- Bluetooth audio (A2DP) is not offered by EchoMuse; JARVIS cannot use the Dot as a
  Bluetooth speaker on this foundation.

## The unlock step is a security bypass — owner decision required

Every foundation above requires unlocking the Echo's bootloader first, and every unlock
route for this device is built on **amonet, a MediaTek bootrom exploit** (via firebreak or
the XDA "amonet-biscuit" archive). The Echo Dot 2 unlock is USB-only (no opening the case
for a normal unit), but it is still a bypass of Amazon's locked bootloader, it can wipe user
data, and the upstream projects warn it can soft-brick a device.

The JARVIS brief says not to use unsupported security bypasses and not to modify the device
without owner approval. JARVIS therefore:

- **does not ship, wrap or automate any exploit**;
- documents the upstream procedure, its risks and its recovery path, and leaves the decision
  and the act to the device owner (Phase 9 gate in `docs/deployment/echo-dot-2.md`);
- remains fully usable without the Echo, using a PC microphone/speaker or another Linux
  device running the JARVIS device agent.
