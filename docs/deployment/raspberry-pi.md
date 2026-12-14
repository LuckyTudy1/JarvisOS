# JARVIS on a Raspberry Pi

A Raspberry Pi makes a good always-on JARVIS computer. It sits on your home network day and
night, uses a few watts, and your Echo Dot connects to it exactly as it would to a PC. With
JARVIS on the Pi your own computer can be switched off: it's needed only to set the Pi up and,
once, for the Dot's own setup.

> **What has been tested.** The Raspberry Pi parts of JARVIS (the installer's checks, the
> watchdog, the power and heat checks, and how it handles the clock and the network after a
> power cut) have automated tests. JARVIS has also been installed and run on **emulated** 64-bit
> ARM: the Debian 12 and Debian 13 that Raspberry Pi OS is built on, running under QEMU on an
> ordinary PC, with QEMU imitating a Pi 5's processor (and a Pi 4's for Debian 13). On both:
>
> - the installer finished, including the speech engines' 64-bit ARM packages, and JARVIS
>   started as its service account and answered;
> - Piper spoke, the "Hey Jarvis" wake word was heard, and Whisper understood "What time is
>   it?", spoken by Piper, exactly;
> - the whole test suite passed.
>
> Doing that found two problems a Pi would have hit, both now fixed: the Dot couldn't find a
> JARVIS that started before the router, and loading speech recognition went online each time.
>
> Emulation is many times slower than a real Pi, and it can't run the network discovery the Dot
> uses, so it says nothing about speed, memory, heat or power. JARVIS has **not** been run on a
> real Raspberry Pi. The
> [hardware acceptance checklist](../testing/hardware-acceptance-checklist.md#c-raspberry-pi-as-the-jarvis-computer)
> lists what to check on the real thing.

## What to buy

| | Recommended | Also works |
|---|---|---|
| Raspberry Pi | **Raspberry Pi 5, 4 GB** | Pi 5 or Pi 4 with 4 GB or more; a 2 GB board with the lighter speech model (below) |
| Power supply | **The official one for your model**: the 27 W USB-C supply for a Pi 5, the 15 W one for a Pi 4 | Nothing else. A weak supply is the most common reason a Pi crashes or corrupts its card |
| Cooling | The Pi 5 **Active Cooler**, or a case with a fan | A heatsink case for a Pi 4 |
| Storage | A **USB or NVMe SSD** (it lasts far longer than a card under constant use) | A good 32 GB or larger microSD card, class A2, from a known brand |
| Network | An Ethernet cable to your router | Wi-Fi |
| Clock battery | For a Pi 5: the official RTC battery, so the clock keeps time through power cuts | Not needed: see [after a power cut](#after-a-power-cut) |

Pi prices went up several times in 2026 because memory got dearer. An old laptop or a
second-hand mini PC running 64-bit Debian works the same way, with
[the ordinary Linux guide](linux-host.md).

You also need your own computer (Windows, Mac or Linux) for the setup, and the Echo Dot guide's
[things to have ready](echo-dot-2.md) if you're connecting a Dot.

## 1. Put Raspberry Pi OS on the card or SSD

On your own computer, install **Raspberry Pi Imager** from raspberrypi.com and run it.

1. Choose your Pi model.
2. For the operating system choose **Raspberry Pi OS (other) → Raspberry Pi OS Lite (64-bit)**.
   Lite has no desktop, which leaves more memory for JARVIS. It must be the **64-bit** one: the
   speech engines don't exist for 32-bit, and the JARVIS installer stops on a 32-bit system.
3. Choose the card or SSD.
4. When Imager offers to customise the settings, say yes and set:
   - **hostname:** `jarvis` (the Pi is then `jarvis.local` on your network);
   - **username and password** of your choice;
   - **Wi-Fi** name and password, with the country set to GB (skip this if you use a cable);
   - **time zone** Europe/London and keyboard layout gb;
   - **SSH:** turned on, with password authentication.
5. Write it, put it in the Pi, connect the network cable if you have one, and power it on.
   The first start takes a couple of minutes.

Raspberry Pi OS based on Debian 13 ("Trixie") is the current release, and Debian 12
("Bookworm") also works.

## 2. Connect to it from your computer

Open a terminal (PowerShell on Windows, Terminal on a Mac) and log in, using the username you
chose:

```bash
ssh yourname@jarvis.local
```

If `jarvis.local` isn't found, use the address your router shows for the Pi instead. Bring the
Pi up to date first:

```bash
sudo apt update && sudo apt full-upgrade -y
```

```bash
sudo reboot
```

## 3. Install JARVIS

Log in again, then:

```bash
sudo apt install -y git
```

```bash
git clone <repository URL> jarvis-os
```

The repository is private, so GitHub asks you to sign in: give your GitHub username, and a
[personal access token](https://github.com/settings/tokens) as the password.

```bash
cd jarvis-os
```

```bash
sudo deploy/install.sh
```

It takes a while on a Pi: it installs a few system packages, JARVIS itself and about 200 MB of
speech models. On a Raspberry Pi it also:

- stops with a clear message if the system is **32-bit** (32-bit Raspberry Pi OS runs a 64-bit
  kernel on a Pi 4 or 5, so it can look 64-bit at first glance);
- names the Pi model, and warns if the Pi has already **run short of power** or **slowed down
  to cool off** since it started.

When it finishes it prints the Control Centre's address, normally `http://jarvis.local:8780`.

**On a 2 GB Pi**, use the lighter speech-recognition model. Add this line to
`/etc/jarvis/jarvisd.env` (`sudo nano /etc/jarvis/jarvisd.env`):

```
JARVIS__VOICE__ASR__MODEL=tiny.en
```

then fetch it and restart JARVIS:

```bash
sudo -u jarvis JARVIS_DATA_DIR=/var/lib/jarvis /opt/jarvis/venv/bin/python /opt/jarvis/bin/fetch_models.py --whisper tiny.en
```

```bash
sudo systemctl restart jarvisd
```

## 4. First run

On your own computer or phone, open `http://jarvis.local:8780` and create the owner account.
It asks for a one-time setup code, which is in the Pi's log:

```bash
sudo journalctl -u jarvisd | grep -i "setup code"
```

Then add your Anthropic API key under **AI models**, check your location under
**Settings → General**, and see [the Linux guide's first run](linux-host.md#first-run) for the
rest.

## 5. Connect the Echo Dot

Follow [the Echo Dot 2nd Gen guide](echo-dot-2.md). In it, the Pi is "the JARVIS computer". The
Dot's own setup (the unlock and EchoMuse's setup wizard) is done from your own computer, with
the Dot plugged into it by USB, and the wizard needs EchoMuse's controller running somewhere
while it works: your own computer is fine.

At [step 4](echo-dot-2.md#4-give-jarvis-the-echomuse-controllers-certificate) the two
certificate files go to the Pi. From your own computer, in the folder that holds them:

```bash
scp server.pem server.key yourname@jarvis.local:
```

then, logged in to the Pi, run that step's two `sudo install` commands in your home folder,
turn the EchoMuse controller off, and restart JARVIS. The Dot finds JARVIS on the Pi by itself.

Using the tall Echo (1st Gen) as a Bluetooth speaker needs a desktop session (the
[Echo speaker guide](../guides/echo-speaker.md)), so it would need the desktop version of
Raspberry Pi OS with someone logged in. That hasn't been tried on a Pi.

## Keeping it running

### What JARVIS does by itself

- **Starts when the Pi powers on**, and **restarts within seconds** if it crashes.
- **Restarts if it hangs.** JARVIS tells systemd every minute that it is still responding. If
  that stops for two minutes, systemd restarts it, and JARVIS first writes to its log where it
  was stuck (`sudo journalctl -u jarvisd`). The Control Centre lists this as the *watchdog*
  service.
- **Finds the network again.** If the Pi starts before your router is ready, or the router
  gives it a new address, JARVIS announces itself on the new address within half a minute, so
  the Dot can find it.
- **Rolls back a bad update** that fails to start three times.
- **Watches the power supply, temperature and disk.** The Control Centre's Overview shows the Pi
  model and temperature, and a warning if the power supply has run short, the Pi is running hot
  or the disk is nearly full. The same warnings go in the log.
- **Writes its settings and credentials safely**, so a power cut can't leave them half-written.

### After a power cut

Everything comes back by itself when the power does: the Pi starts, JARVIS starts, and the Dot
reconnects. The Pi usually starts before the router is ready. JARVIS waits for the router and
announces itself as soon as the Pi has an address, so give it a minute or two. Alarms, timers and reminders that fell due while it was off aren't rung late: JARVIS
tells you on the next device it can, "While I was offline, I missed an alarm at 7 am."

A Raspberry Pi has no battery-backed clock (a Pi 5 has one only with the optional battery), so
after a power cut it starts with an old time and corrects it from the internet a few seconds
later. JARVIS handles that too: an alarm the clock jumps past by more than five minutes is
reported as missed instead of ringing hours late. If your internet is down when the power comes
back, the Pi can't correct its clock until it returns, and alarms are wrong until then. The Pi 5
RTC battery avoids that.

### What you should do

1. **Use the official power supply.** If the Overview ever says the power supply ran short,
   replace the supply or its cable before anything else.
2. **Keep it cool.** Give it a fan or heatsink, and somewhere with air around it.
3. **Turn on the Pi's own watchdog**, which restarts the whole Pi if it ever freezes completely.
   See whether it's on:

   ```bash
   systemctl show -p RuntimeWatchdogUSec
   ```

   If it says `0`, turn it on (the Pi's watchdog can't count beyond 15 seconds):

   ```bash
   sudo mkdir -p /etc/systemd/system.conf.d
   ```

   ```bash
   printf '[Manager]\nRuntimeWatchdogSec=14\n' | sudo tee /etc/systemd/system.conf.d/watchdog.conf
   ```

   ```bash
   sudo reboot
   ```

   To undo it, delete that file and reboot.
4. **Keep a copy of your backups off the Pi.** SD cards wear out. Make a backup on the
   **Updates** page now and then, and copy the backups to your own computer. On the Pi:

   ```bash
   sudo tar -czf ~/jarvis-backups.tar.gz -C /var/lib/jarvis backups
   ```

   then on your own computer:

   ```bash
   scp yourname@jarvis.local:jarvis-backups.tar.gz .
   ```

   The backups include the key that unlocks your saved credentials, so keep that copy as
   private as the Pi itself.
5. **Update it once a month or so**: Raspberry Pi OS with the `apt` commands in step 2, then a
   reboot; JARVIS from its **Updates** page.
6. **If you like, ask your router to always give the Pi the same address.** Routers call this
   an *address reservation* or *DHCP reservation*. JARVIS copes with a new address by itself,
   but with a fixed one, `jarvis.local` and the router's address for the Pi never change.

## Checking on it

```bash
sudo systemctl status jarvisd
```

```bash
sudo journalctl -u jarvisd -f
```

The Pi's own view of its power and temperature (`throttled=0x0` means no problems since it
started):

```bash
vcgencmd get_throttled
```

```bash
vcgencmd measure_temp
```

## How fast it is

Not measured on a Pi yet. On the 4-core test computer in the
[benchmark report](../reports/benchmark-report.md), recognising a spoken phrase took 0.3–0.6
seconds. A Pi 5 will be slower, and a Pi 4 slower still, by amounts nobody has measured. To
measure yours (it takes a few minutes and changes nothing):

```bash
sudo /opt/jarvis/venv/bin/python ~/jarvis-os/scripts/benchmark.py --models /var/lib/jarvis/models
```

Please add the results to the benchmark report, under the Pi's name.

## Troubleshooting

| Problem | What to do |
|---|---|
| The installer says *This is a 32-bit system* | Write the card again with **Raspberry Pi OS Lite (64-bit)**. |
| The Overview says the power supply ran short | Use the official power supply for your model, plugged straight into the wall, with its own cable. |
| The Overview says it's running hot | Fit the Active Cooler or a fan case, and don't shut it in a cupboard. |
| `jarvis.local` isn't found | Use the Pi's address from your router's list of devices. |
| The Dot doesn't connect after a power cut | Give it two minutes. Then `sudo journalctl -u jarvisd \| grep mDNS` should end with *advertising jarvis.local. on* the Pi's address. If it says *waiting for a local network address*, the Pi isn't on your network yet: check the router. |
| The Dot doesn't connect | See [the Echo Dot guide's "If something goes wrong"](echo-dot-2.md#if-something-goes-wrong). The Pi and the Dot must be on the same network. |
| The Dot keeps dropping off on Wi-Fi | Use an Ethernet cable for the Pi if you can. Otherwise turn off the Pi's Wi-Fi power saving: `nmcli -t -f NAME connection show --active` gives the connection's name, then `sudo nmcli connection modify "NAME" 802-11-wireless.powersave 2` and reboot. |
| Replies are slow | Use `tiny.en` (step 3), and a Pi 5 rather than a Pi 4. |
| JARVIS keeps restarting | `sudo journalctl -u jarvisd -n 100`. *Watchdog timeout* means it hung: the lines after it show where. Please report it. |

More in [the Linux guide](linux-host.md#troubleshooting).
