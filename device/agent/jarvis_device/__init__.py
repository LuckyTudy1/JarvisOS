"""``jarvis-device``: turn a PC or Raspberry Pi into a JARVIS microphone/speaker.

It speaks the same Echo Link (EchoMuse) device contract as an Echo Dot running emOS, so the
JARVIS host treats both identically. Wake-word detection, speech recognition and synthesis
all run on the JARVIS host; the agent only moves audio, shows LED states in the terminal and
maps keys to the Echo Dot's buttons.
"""

__version__ = "0.4.0"
