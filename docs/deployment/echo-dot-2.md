# Using an Echo Dot (2nd Gen) with JARVIS: the owner-approved stage

> **Status: not performed.** No physical Echo Dot was available to the JARVIS project. Nothing
> on this page has been run on a real unit. The JARVIS side of the connection (Echo Link) is
> implemented and tested only against a simulated device that follows the EchoMuse wire
> contract. Treat this page as a plan for the owner to carry out, not a tested procedure.

> **Only for the Echo Dot 2nd Gen (RS03QR)**: hard plastic, buttons on top, no clock. If your
> Dot is covered in fabric, or shows the time, it's a 3rd Gen, and **this page doesn't apply**.
> No way is known to run other software on the 3rd Gen with Clock; see
> [other Echo Dots](../research/hardware-compatibility.md#other-echo-dots-including-the-owners-3rd-gen-with-clock)
> for what you can do instead.

JARVIS never changes an Echo Dot by itself. It contains no unlock tool, flashing tool or
exploit, and it doesn't run one for you. Putting JARVIS on an Echo Dot is a separate stage
that only the device's owner can decide on and carry out, using the upstream projects' own
instructions, after the checks below.

## Do you need to do this at all?

Probably not at first. JARVIS works fully without the Echo:

- run `jarvis-device` on the JARVIS computer itself (`sudo deploy/install.sh --device`), or
- run it on any other Linux machine with a microphone and speaker, such as a spare Raspberry Pi.

Use JARVIS that way for a while. Move to the Echo only if you want its microphones, speaker
and light ring, and you accept the risks below.

## What the Echo stage involves

| Step | Who does it | Reversible? |
|---|---|---|
| Unlock the bootloader with **firebreak** (built on **amonet**, a MediaTek bootrom exploit, over USB) | The owner, following upstream instructions | **No.** Upstream says the bootloader stays unlocked even after returning to stock |
| Install **emOS** and the **EchoMuse** device daemon | The owner, following upstream instructions | Upstream keeps a copy of the original boot image for restoring it |
| Connect the Dot to Wi-Fi and to JARVIS | The owner, then JARVIS | Yes: remove the device in the Control Centre |
| Approve the Dot in the Control Centre | The owner (PIN or password) | Yes |

### Risks you accept by unlocking

- Unlocking is a security bypass of Amazon's locked bootloader. It is not supported by Amazon.
- It can wipe what's on the device, and the upstream projects warn that it can soft-brick it.
- Alexa stops working on that unit. It will no longer get Amazon software.
- emOS runs the Dot's own 2016-era vendor kernel (Linux 3.18). Keep the Dot on a home network
  you trust. Its Wi-Fi supports WPA2 only, not WPA3.
- Bluetooth audio isn't available on this foundation (see the
  [hardware compatibility report](../research/hardware-compatibility.md)).

### What JARVIS will not support

- Opening the case, shorting test points, soldering, or anything else physical. Upstream
  describes the Dot 2 unlock as USB-only. If the instructions for your unit ask for anything
  physical, stop: that's outside what JARVIS supports.
- Any route that needs your Amazon password, or that uses the Amazon or Alexa account
  interfaces automatically.
- A root shell on the Dot. JARVIS doesn't implement EchoMuse's `/shell` channel and never
  needs root access to the device.

## The approval gate

Don't start until every box is ticked. Write the answers in the record sheet at the end.

- [ ] **Ownership.** You own this Echo Dot and accept the risks above.
- [ ] **Right model.** The label under the base says **RS03QR**, and the Alexa app's device
      page says *Echo Dot (2nd Generation)*. Upstream tools also check that the device
      reports the product name `BISCUIT` before they change anything. If any check
      disagrees, stop.
- [ ] **JARVIS works without the Echo.** The JARVIS computer runs well and passes its health
      check, and a `jarvis-device` microphone and speaker work with it. If the Echo stage goes
      wrong, you still have a working assistant.
- [ ] **Exact upstream versions.** You've written down the firebreak, emOS and EchoMuse
      versions you'll use, and read *their* current instructions and recovery documentation
      for that version. JARVIS was written against EchoMuse commit `044c34f`
      (3 December 2026). The wire contract has no version number, so a much newer EchoMuse
      may need JARVIS changes.
- [ ] **Recovery is verified, not just read about.** Upstream emOS keeps an escrowed copy of
      the original boot image and can restore it. As part of the upstream install:
      1. copy the escrowed image off the device to **two** places (for example this
         computer and a USB stick);
      2. record its SHA-256 checksum and check that both copies match it;
      3. confirm that you can reach the upstream recovery path for your version (the one
         its documentation names), **before** you connect the Dot to JARVIS.
      If any part of that doesn't work, stop and restore. Don't continue on an unverified
      recovery path.
- [ ] **Amazon account (optional, recommended).** Deregister the Dot in the Alexa app so it no
      longer appears on your account. You do this yourself; JARVIS never signs in to Amazon.

## Steps

1. **Unlock and install emOS + EchoMuse**, following the upstream instructions for the
   versions you recorded. JARVIS doesn't copy their commands here: they change between
   releases, and nobody on the JARVIS project has run them.
2. **Verify recovery** as described in the gate above.
3. **Connect the Dot to Wi-Fi** (WPA2), following upstream.
4. **Let it find JARVIS.** JARVIS advertises `_emcontroller._tcp` by mDNS on the home
   network, so EchoMuse should find it without an address. If your network blocks mDNS,
   give the Dot the controller address the upstream way:
   `ws://<jarvis-computer>:8780`.
5. **Approve it.** In the Control Centre go to **Devices**. The Dot appears as *pending*.
   Check the name and address, then choose **Approve**; you'll be asked for your PIN or
   password. Until you approve it, JARVIS ignores everything the Dot sends.
6. **Lock the link (recommended).** On the device, choose **Issue link token**. Give the token to
   the Dot as the upstream documentation describes. Then turn on **Devices must present the link token issued to them**
   in Settings → Security. After a Dot has used its token once, JARVIS refuses it without
   the token.
7. **Run the hardware acceptance checklist**
   ([`docs/testing/hardware-acceptance-checklist.md`](../testing/hardware-acceptance-checklist.md))
   and record the results. Only items you have actually seen work on the real Dot may be
   marked as real-device validated.

## If something goes wrong

| Symptom | What to do |
|---|---|
| The Dot doesn't appear in Devices | Check it's on the same network and subnet. Check that `server.allow_networks` includes its address (Settings → Security). Try the manual controller address. |
| It appears but stays *pending* | Approve it, and check the Logs page (source `jarvis.echolink`) for refusals. |
| *Refused: token* in Logs | The Dot has used a token before. Give it the current token, or remove the device and approve it again. |
| Light ring shows the upstream "link down" colour | The JARVIS computer is off or unreachable. Alarms and timers live on the JARVIS computer. |
| The Dot won't boot | Use the upstream recovery path and the escrowed boot image you verified. JARVIS can't help on the device itself. |

To take the Dot out of JARVIS, remove it on the Devices page. That deletes its token and
history. It doesn't change the Dot. To return it towards stock, follow upstream's restore
instructions. Upstream says the bootloader stays unlocked afterwards.

## Updating the Dot

JARVIS doesn't update Echo firmware or emOS. Its Updates page only updates the JARVIS
software on the JARVIS computer. Updating emOS or EchoMuse is a manual stage. Use upstream's
own tooling, repeat the version and recovery checks above, and run the acceptance checklist
again afterwards.

## Record sheet

Keep this with your backups.

```
Date:
Unit label / model:           RS03QR
Serial (last 4 only):
firebreak version:
emOS version:
EchoMuse commit:
JARVIS OS version:
Escrowed boot image SHA-256:
Copy 1 location:              Copy 2 location:
Recovery path checked on (date):
Acceptance checklist run on (date):
Notes:
```
