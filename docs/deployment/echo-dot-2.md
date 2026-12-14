# Using an Echo Dot (2nd Gen) with JARVIS: the owner-approved stage

> **Status: not performed.** No physical Echo Dot was available to the JARVIS project. Nothing
> on this page has been run on a real unit. The JARVIS side of the connection (Echo Link) is
> implemented and tested only against a simulated device that follows the EchoMuse wire
> contract. Treat this page as a plan for the owner to carry out, not a tested procedure.
>
> **Re-checked against upstream on 14 December 2026** (EchoMuse `45263e3`). Its wire contract
> had changed once since JARVIS was written (`044c34f`, 3 December): an optional
> `playback_started` message, which JARVIS ignores. The check found one real problem, now
> fixed: upstream's setup wizard gives the Dot link credentials, and a Dot holding them only
> connects over an encrypted link that JARVIS didn't offer. See
> [step 4](#4-give-jarvis-the-echomuse-controllers-certificate). The same day JARVIS learnt
> EchoMuse's private listening, so the Dot listens for "Jarvis" itself
> ([what the Dot becomes](#what-the-dot-becomes)). While checking it, a second problem turned up
> and was fixed: with the wake engine set to "device", JARVIS sent one wake-word setting in a
> form the Dot rejects, which would have made it ignore all the settings in that message.

> **Only for the Echo Dot 2nd Gen (RS03QR)**: hard plastic, buttons on top, no clock. If your
> Dot is covered in fabric, or shows the time, it's a 3rd Gen, and **this page doesn't apply**.
> No way is known to run other software on the 3rd Gen with Clock; see
> [other Echo Dots](../research/hardware-compatibility.md#other-echo-dots-including-the-owners-3rd-gen-with-clock)
> for what you can do instead.

JARVIS never changes an Echo Dot by itself. It contains no unlock tool, flashing tool or
exploit, and it doesn't run one for you. Putting JARVIS on an Echo Dot is a separate stage
that only the device's owner can decide on and carry out, using the upstream projects' own
instructions, after the checks below.

## What the Dot becomes

After this stage the Dot **no longer runs Amazon's software**. Fire OS and Alexa are replaced
by emOS and the EchoMuse device software, and the Dot works as JARVIS in that room. It isn't an
Alexa with JARVIS bolted on:

- **It listens for "Jarvis" itself.** Until it hears the wake word, no audio leaves the Dot.
  Then it sends what you say to the JARVIS computer, and stops when you stop speaking. As with
  every wake-word system, Amazon's included, a false wake sends a few seconds you didn't mean
  to. You can choose to have the Dot stream to JARVIS all the time instead (Settings →
  Security → *Where an Echo Dot listens*), but there's no need to.
- **The JARVIS computer does the thinking**: speech recognition, Claude, JARVIS's voice, and
  your timers, alarms and routines. JARVIS can't run on the Dot itself: with its speech engines
  it used 590–680 MB of memory in the [benchmarks](../reports/benchmark-report.md), and the Dot
  has 512 MB in all. So the JARVIS computer must be on for the Dot to answer: a Raspberry Pi
  that's always on is the recommended one ([guide](raspberry-pi.md)), so your own computer can
  be off.
- **Its light ring shows JARVIS's colours**, its four buttons work (action, volume up and down,
  microphone off), and its speaker plays JARVIS's replies, music and alarms. The microphone-off
  button is handled on the Dot, so nothing can turn the microphones back on remotely.

## Buying one

The Echo Dot 2nd Gen was sold from 2016 to about 2018, so you'll be buying second-hand. Check:

- **The model.** The base is printed with **RS03QR**. Ask the seller for a photo of it if you
  can't see it. The 2nd Gen is hard plastic, black or white, with **four buttons on top**
  (volume down, volume up, microphone off, action) and a light ring around the edge. It has
  no clock and no fabric cover.
- **Not the 1st Gen Dot (2015)**, which looks similar but has a ring you turn for volume and
  only two buttons. **Not a 3rd Gen** or later: they're covered in fabric, and JARVIS can't use
  them.
- **It works.** It powers on, the ring lights, and all four buttons respond. A Dot that
  restarts by itself, or won't stay on, is worth avoiding.
- **It's been removed from the seller's Amazon account** (in their Alexa app), so you can set
  it up with Alexa and try it as a Bluetooth speaker first.
- **Power.** Amazon's own adapter, or a good USB charger and cable. Weak ones cause crackling
  and restarts.
- **A micro-USB cable that carries data**, not one meant only for charging. Upstream's setup
  connects the Dot to a computer with it; their own instructions list everything else you
  need.

Upstream EchoMuse also supports the tall **Echo 2nd Gen (2017)**, but JARVIS hasn't been
written or tested for it. It isn't the same as your tall 1st Gen Echo.

**Until you decide to unlock it**, a 2nd Gen Dot works with JARVIS like any Echo: as its
speaker over Bluetooth, with Alexa left as it is ([guide](../guides/echo-speaker.md)).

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
- If you turn on HTTPS for the Control Centre (`server.tls_certfile`), a Dot **without** EchoMuse
  credentials can't connect: it only speaks plain `ws://`. A Dot with them uses the encrypted
  Echo link on its own port either way.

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
      (3 December 2026) and re-checked against `45263e3` (14 December 2026), which is also what
      its private listening follows. The wire contract has no version number, so a much newer
      EchoMuse may need JARVIS changes.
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

### 1. Unlock and install emOS + EchoMuse

Follow the upstream instructions for the versions you recorded. JARVIS doesn't copy their
commands here: they change between releases, and nobody on the JARVIS project has run them.
Upstream's own controller has a setup wizard for this, so you'll run the EchoMuse controller
while you do it.

**Let the wizard finish completely.** Among other things it installs the wake-word files on the
Dot (the openWakeWord runtime and the standard wake words, "Hey Jarvis" among them; upstream
`em_oww_assets.py`). The Dot needs them to listen for "Jarvis" by itself. JARVIS can't install
them later: upstream does that over its root-shell channel, which JARVIS deliberately doesn't
have.

### 2. Verify recovery

As described in the gate above.

### 3. Connect the Dot to Wi-Fi

WPA2, following upstream.

### 4. Give JARVIS the EchoMuse controller's certificate

Upstream's wizard (and approving a Dot in the EchoMuse controller) gives the Dot **link
credentials**: the controller's CA certificate and a token. From then on the Dot connects only
over an encrypted link (`wss://`, port 8770), and only to a server holding the EchoMuse
controller's certificate. It won't connect to JARVIS's ordinary port at all.

So give JARVIS that certificate. In the EchoMuse controller's data there's a `tls` folder
(`data/tls/` in its Docker setup; upstream's quickstart says where it is for the Home
Assistant add-on). It holds four files. Copy **only `server.pem` and `server.key`** to the
JARVIS computer, into the folder you're in, then:

```bash
sudo install -d -o jarvis -g jarvis -m 0700 /var/lib/jarvis/echomuse-tls
```

```bash
sudo install -o jarvis -g jarvis -m 0600 server.pem server.key /var/lib/jarvis/echomuse-tls/
```

JARVIS never needs `ca.key`, the key that signs certificates: leave it where it is. Keep a
backup of the whole EchoMuse data folder with your other backups, because upstream's tools
need it again for a restore.

**Then turn the EchoMuse controller off.** It advertises itself on the network the same way
JARVIS does, and it uses port 8770. Restart JARVIS:

```bash
sudo systemctl restart jarvisd
```

Its log should say *Encrypted Echo link (wss) on port 8770*:

```bash
sudo journalctl -u jarvisd -n 50 | grep -i "echo link"
```

If it says the port is in use, the EchoMuse controller is still running. If it says the
certificate isn't for `echomuse-controller`, you copied the wrong files. If your computer has a
firewall, allow port 8770 from your home network, as well as 8780. The folder and port can be
changed with `JARVIS__DEVICES__ECHOLINK_TLS_DIR` and `JARVIS__DEVICES__ECHOLINK_TLS_PORT` in
`/etc/jarvis/jarvisd.env` (0 turns the encrypted link off).

A Dot that holds no credentials (if you set it up without upstream's wizard and never approved
it in the EchoMuse controller) connects to JARVIS's ordinary port instead, unencrypted, and
needs none of this.

### 5. Let it find JARVIS

JARVIS advertises `_emcontroller._tcp` by mDNS on the home network, with the encrypted port, so
EchoMuse should find it without an address. If your network blocks mDNS, give the Dot the
controller address the upstream way: `<jarvis-computer>`, port 8780, encrypted port 8770.

### 6. Approve it

In the Control Centre go to **Devices**. The Dot appears as *pending*. Check the name and
address, then choose **Approve**; you'll be asked for your PIN or password. Until you approve
it, JARVIS ignores everything the Dot sends.

When you approve it, JARVIS **remembers the token the Dot presented** (only its hash). From
then on JARVIS refuses anything that claims to be that Dot without that token. Once the Dot
has linked, you can turn on **Devices must present the link token issued to them** in
Settings → Security; it accepts the remembered token. Don't use **Issue link token** for this
Dot: it can't receive a new token without upstream's tools, and would be refused.

### 7. Check it listens for "Jarvis" itself

On the Devices page, open the Dot. **Wake word** should say *Heard on this device. Nothing is
sent until it hears "Jarvis"*. Say "Jarvis" and a question: the ring lights, and JARVIS
answers on the Dot.

If it says *Not available on this device*, the Dot couldn't load its wake-word files (the
reason is shown, and it's in the Logs page). The action button still works, and the Dot still
sends nothing until you press it: it never falls back to streaming. Put the files back with
upstream's tools, then restart the Dot. If it says *Waiting for the device*, the Dot hasn't
reported yet: give it a minute, then check its EchoMuse version.

### 8. Run the hardware acceptance checklist
   ([`docs/testing/hardware-acceptance-checklist.md`](../testing/hardware-acceptance-checklist.md))
   and record the results. Only items you have actually seen work on the real Dot may be
   marked as real-device validated.

## If something goes wrong

| Symptom | What to do |
|---|---|
| The Dot doesn't appear in Devices | If upstream's wizard set it up, JARVIS needs the EchoMuse controller's certificate ([step 4](#4-give-jarvis-the-echomuse-controllers-certificate)): check the log says *Encrypted Echo link (wss) on port 8770*, that the EchoMuse controller is off, and that a firewall isn't blocking 8770. Check it's on the same network and subnet, and that `server.allow_networks` includes its address (Settings → Security). Try the manual controller address. |
| It appears but stays *pending* | Approve it, and check the Logs page (source `jarvis.echolink`) for refusals. |
| *Refused: token* in Logs | The Dot presented a different token from the one JARVIS remembered, for example after upstream's tools gave it new credentials. Remove the device on the Devices page and approve it again. |
| Light ring shows the upstream "link down" colour | The JARVIS computer is off or unreachable. Alarms and timers live on the JARVIS computer. |
| It doesn't respond to "Jarvis", but the action button works | See [step 7](#7-check-it-listens-for-jarvis-itself). If **Wake word** says it's heard on the device, it may need a lower wake threshold: Devices → **Edit** → *Its own wake word sensitivity*, then move **Wake threshold** down. JARVIS sends the new value to the Dot straight away. |
| It wakes when nobody said "Jarvis" | Raise its **Wake threshold** the same way, or raise **Frames needed in a row** on the Voice page (the Dot accepts 1 to 4). |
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
EchoMuse server.pem/.key copied to JARVIS on (date):
EchoMuse data folder backed up to:
Wake word heard on the Dot (Devices page says so) on (date):
Escrowed boot image SHA-256:
Copy 1 location:              Copy 2 location:
Recovery path checked on (date):
Acceptance checklist run on (date):
Notes:
```
