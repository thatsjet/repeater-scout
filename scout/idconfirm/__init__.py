"""Confirms that a heard repeater is the listing Repeater Scout thinks it is,
by its CW ID, its voice ID or its CTCSS tone.

  audio     the 16-bit PCM the decoders take, and the DSP they share
  ctcss     the subaudible tone on a repeater's output
  cw        a CW (Morse) ID
  voice     a voice ID, transcribed by whisper.cpp
  callsign  callsigns in CW, transcript or plain text
  match     the rules that decide which listing was heard, and whether its tone may be written

The CTCSS and CW decoders are pure Python, cheap enough for one Pi 5 core.
"""
