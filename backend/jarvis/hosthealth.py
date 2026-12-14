"""Is the computer JARVIS runs on healthy? Power, heat and disk space, as Linux reports them.

A Raspberry Pi left on for months fails in predictable ways: a weak power supply (under-voltage,
which causes random crashes and can corrupt the SD card), overheating (it slows itself down) and
a full disk. Linux reports all three, so JARVIS reads them, shows them on the Control Centre's
Overview and logs a warning when one starts. Nothing here needs privileges; anything a computer
doesn't report is left out rather than guessed.
"""

from __future__ import annotations

import asyncio
import logging
import shutil
import time
from pathlib import Path
from typing import Any

log = logging.getLogger("jarvis.host")

HOT_C = 80.0  # a Raspberry Pi 4 or 5 starts slowing itself down here
DISK_FULL_PERCENT = 90.0
CHECK_SECONDS = 5.0  # the Pi's own under-voltage flag covers only the last couple of seconds

UNDERVOLTAGE = ("Too little power: the power supply can't keep up (under-voltage). That causes random "
                "crashes and can corrupt the SD card. Use the official Raspberry Pi power supply.")


class HostHealth:
    def __init__(self, root: Path = Path("/"), data_dir: Path | None = None):
        self.root = root
        self.data_dir = data_dir
        self.model = self._model()
        self.undervoltage_seen = 0
        self.last_undervoltage: float | None = None
        self._undervoltage = False
        self._hot = False
        self._disk_full = False
        self._report: dict[str, Any] | None = None

    # ------------------------------------------------------------------ readings
    def _read(self, path: Path) -> str | None:
        try:
            return path.read_text(encoding="utf-8", errors="replace").strip("\0\n ")
        except OSError:
            return None

    def _model(self) -> str | None:
        for rel in ("proc/device-tree/model", "sys/firmware/devicetree/base/model"):
            text = self._read(self.root / rel)
            if text:
                return text
        return None

    def temperature_c(self) -> float | None:
        """The hottest thermal sensor, in °C."""
        temps = []
        for zone in sorted((self.root / "sys/class/thermal").glob("thermal_zone*")):
            raw = self._read(zone / "temp")
            try:
                value = int(raw or "") / 1000
            except ValueError:
                continue
            if -40 < value < 150:
                temps.append(value)
        return round(max(temps), 1) if temps else None

    def undervoltage(self) -> bool | None:
        """The Raspberry Pi's own under-voltage alarm (the rpi_volt sensor), or None elsewhere."""
        for hwmon in sorted((self.root / "sys/class/hwmon").glob("hwmon*")):
            if self._read(hwmon / "name") == "rpi_volt":
                return self._read(hwmon / "in0_lcrit_alarm") == "1"
        return None

    def disk_percent(self) -> float | None:
        if self.data_dir is None:
            return None
        try:
            du = shutil.disk_usage(self.data_dir)
        except OSError:
            return None
        return round(100 * du.used / du.total, 1) if du.total else None

    # ------------------------------------------------------------------ checks
    def check(self) -> dict[str, Any]:
        """Read everything once, log what has just gone wrong or recovered, and return the report."""
        uv = self.undervoltage()
        if uv and not self._undervoltage:
            self.undervoltage_seen += 1
            self.last_undervoltage = time.time()
            log.warning(UNDERVOLTAGE)
        elif uv is False and self._undervoltage:
            log.info("power is back to normal")
        self._undervoltage = bool(uv)

        temp = self.temperature_c()
        hot = temp is not None and temp >= HOT_C
        if hot and not self._hot:
            log.warning("this computer is at %.0f °C and slowing itself down to cool off: give it a heatsink or fan", temp)
        self._hot = hot

        disk = self.disk_percent()
        full = disk is not None and disk >= DISK_FULL_PERCENT
        if full and not self._disk_full:
            log.warning("the disk holding JARVIS's data is %.0f%% full", disk)
        self._disk_full = full

        warnings = []
        if uv:
            warnings.append(UNDERVOLTAGE)
        elif self.undervoltage_seen:
            when = time.strftime("%d %b %H:%M", time.localtime(self.last_undervoltage))
            warnings.append(f"The power supply ran short {self.undervoltage_seen} time"
                            f"{'s' if self.undervoltage_seen > 1 else ''} since JARVIS started (last at {when}). "
                            "Use the official Raspberry Pi power supply.")
        if hot:
            warnings.append(f"Running hot ({temp:.0f} °C), so it is slowing itself down. Give it a heatsink or fan.")
        if full:
            warnings.append(f"The disk is {disk:.0f}% full. JARVIS needs space for its database and updates.")
        return {"model": self.model, "temperature_c": temp, "undervoltage": uv,
                "undervoltage_seen": self.undervoltage_seen, "warnings": warnings}

    def last(self) -> dict[str, Any]:
        """The latest report, for the Control Centre."""
        if self._report is None:
            self._report = self.check()
        return self._report

    async def run(self) -> None:
        while True:
            self._report = self.check()
            await asyncio.sleep(CHECK_SECONDS)
