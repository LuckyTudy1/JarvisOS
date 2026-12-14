"""Power, heat and disk checks (jarvis/hosthealth.py), against a pretend Raspberry Pi's /proc and /sys."""

from __future__ import annotations

import logging
from pathlib import Path

from jarvis.hosthealth import HostHealth


def fake_pi(root: Path, temp_milli: int = 48_312, undervoltage: str = "0") -> Path:
    (root / "proc/device-tree").mkdir(parents=True)
    (root / "proc/device-tree/model").write_bytes(b"Raspberry Pi 5 Model B Rev 1.0\0")
    zone = root / "sys/class/thermal/thermal_zone0"
    zone.mkdir(parents=True)
    (zone / "type").write_text("cpu-thermal\n")
    (zone / "temp").write_text(f"{temp_milli}\n")
    for n, name in enumerate(("cpu_thermal", "rpi_volt")):
        hw = root / f"sys/class/hwmon/hwmon{n}"
        hw.mkdir(parents=True)
        (hw / "name").write_text(name + "\n")
    (root / "sys/class/hwmon/hwmon1/in0_lcrit_alarm").write_text(undervoltage + "\n")
    return root


def set_undervoltage(root: Path, value: str) -> None:
    (root / "sys/class/hwmon/hwmon1/in0_lcrit_alarm").write_text(value + "\n")


def test_a_healthy_pi(tmp_path):
    report = HostHealth(fake_pi(tmp_path)).check()
    assert report == {"model": "Raspberry Pi 5 Model B Rev 1.0", "temperature_c": 48.3, "undervoltage": False,
                      "undervoltage_seen": 0, "warnings": []}


def test_a_computer_that_reports_nothing_is_not_guessed_about(tmp_path):
    report = HostHealth(tmp_path).check()
    assert report == {"model": None, "temperature_c": None, "undervoltage": None, "undervoltage_seen": 0,
                      "warnings": []}


def test_undervoltage_is_counted_logged_and_remembered(tmp_path, caplog):
    root = fake_pi(tmp_path)
    health = HostHealth(root)
    set_undervoltage(root, "1")
    with caplog.at_level(logging.WARNING, logger="jarvis.host"):
        report = health.check()
        health.check()  # still short: one episode, logged once
    assert report["undervoltage"] is True and report["undervoltage_seen"] == 1
    assert "official Raspberry Pi power supply" in report["warnings"][0]
    assert sum("under-voltage" in r.message for r in caplog.records) == 1
    set_undervoltage(root, "0")
    report = health.check()
    assert report["undervoltage"] is False
    assert report["warnings"][0].startswith("The power supply ran short 1 time since JARVIS started")
    set_undervoltage(root, "1")
    health.check()
    set_undervoltage(root, "0")
    assert "ran short 2 times" in health.check()["warnings"][0]


def test_hot_and_full(tmp_path, caplog, monkeypatch):
    import jarvis.hosthealth as hh

    root = fake_pi(tmp_path, temp_milli=81_500)
    monkeypatch.setattr(hh.shutil, "disk_usage", lambda _p: type("U", (), {"total": 100, "used": 95, "free": 5})())
    with caplog.at_level(logging.WARNING, logger="jarvis.host"):
        report = HostHealth(root, data_dir=tmp_path).check()
    assert report["temperature_c"] == 81.5
    assert [w.split(" ")[0] for w in report["warnings"]] == ["Running", "The"]
    assert "heatsink or fan" in report["warnings"][0] and "95% full" in report["warnings"][1]
    assert any("slowing itself down" in r.message for r in caplog.records)


def test_the_overview_reports_it(owner_client):
    status = owner_client.get("/api/v1/status").json()
    assert set(status["host_health"]) == {"model", "temperature_c", "undervoltage", "undervoltage_seen", "warnings"}
    assert any(s["name"] == "host-health" for s in status["services"])
