"""Choosing the device agent's microphone and speaker, without real sound hardware."""

import sys
from types import SimpleNamespace

import pytest

from jarvis_device import __main__ as cli
from jarvis_device.audio import describe_devices, device_error, list_devices, sound_device

HOSTAPIS = [{"name": "ALSA"}, {"name": "Windows WASAPI"}]
DEVICES = [
    {"name": "HDA Intel PCH: ALC257 Analog (hw:0,0)", "hostapi": 0, "max_input_channels": 2, "max_output_channels": 2},
    {"name": "USB Speakerphone", "hostapi": 0, "max_input_channels": 1, "max_output_channels": 0},
    {"name": "Echo-6XY", "hostapi": 1, "max_input_channels": 0, "max_output_channels": 2},
    {"name": "default", "hostapi": 0, "max_input_channels": 32, "max_output_channels": 32},
]


def fake_sounddevice(devices=DEVICES, default=(3, 3)):
    return SimpleNamespace(query_devices=lambda: devices, query_hostapis=lambda: HOSTAPIS,
                           default=SimpleNamespace(device=list(default)))


def test_a_device_is_a_number_or_part_of_a_name():
    assert sound_device(None) is None
    assert sound_device("  ") is None
    assert sound_device(" 3 ") == 3
    assert sound_device("USB Audio") == "USB Audio"
    assert sound_device("Echo-6XY") == "Echo-6XY"


def test_the_list_separates_microphones_from_speakers_and_marks_the_defaults():
    text = describe_devices(DEVICES, HOSTAPIS, default_in=1, default_out=2)
    mics, speakers = text.split("Microphones (--input-device):")[1].split("Speakers (--output-device):")
    assert "USB Speakerphone" in mics and "Echo-6XY" not in mics
    assert "Echo-6XY" in speakers and "USB Speakerphone" not in speakers
    assert "  *   1  USB Speakerphone  (ALSA)" in mics
    assert "  *   2  Echo-6XY  (Windows WASAPI)" in speakers
    assert "    0  HDA Intel" in speakers  # listed, not the default
    assert "Bluetooth speaker" in text


def test_an_empty_list_says_so():
    text = describe_devices([], HOSTAPIS, -1, -1)
    assert text.count("(none found)") == 2


def test_listing_reads_portaudio_through_sounddevice():
    text = list_devices(fake_sounddevice(default=(0, 2)))
    assert "  *   2  Echo-6XY" in text and "  *   0  HDA Intel" in text


def test_the_command_lists_devices_without_looking_for_jarvis(monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "sounddevice", fake_sounddevice())
    monkeypatch.setattr(cli, "discover", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no discovery")))
    assert cli.main(["--list-devices"]) == 0
    assert "Echo-6XY" in capsys.readouterr().out


def test_listing_without_sounddevice_explains_what_to_install(monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "sounddevice", None)  # makes "import sounddevice" fail
    assert cli.main(["--list-devices"]) == 1
    assert "device-audio" in capsys.readouterr().out


def test_a_device_that_cannot_be_opened_points_at_the_list():
    msg = device_error("speaker", "Echo", ValueError("No output device matching 'Echo'"))
    assert msg.startswith("Couldn't open the speaker 'Echo': No output device matching 'Echo'")
    assert "jarvis-device --list-devices" in msg
    assert "default microphone" in device_error("microphone", None, OSError("busy"))


def test_a_missing_speaker_stops_the_agent_with_that_message(monkeypatch):
    from jarvis_device.audio import SoundDeviceAudio

    closed = []

    class Stream:
        def __init__(self, **kw):
            if kw["device"] == "Echo":
                raise ValueError("No output device matching 'Echo'")

        def start(self):
            pass

        def stop(self):
            closed.append("stopped")

        def close(self):
            closed.append("closed")

    sd = SimpleNamespace(RawInputStream=Stream, RawOutputStream=Stream, PortAudioError=OSError)
    monkeypatch.setitem(sys.modules, "sounddevice", sd)
    audio = SoundDeviceAudio(input_device=None, output_device="Echo")
    with pytest.raises(SystemExit) as stopped:
        audio.start(lambda frame: None)
    assert "Couldn't open the speaker 'Echo'" in str(stopped.value)
    assert closed == ["stopped", "closed"]  # the microphone it had already opened is closed again


def test_jarvis_on_the_same_computer_is_found_without_mdns():
    import socket

    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    try:
        port = server.getsockname()[1]
        assert cli.local_jarvis(port) == f"ws://127.0.0.1:{port}"
    finally:
        server.close()
    assert cli.local_jarvis(port, timeout=0.2) is None  # nothing listening any more
