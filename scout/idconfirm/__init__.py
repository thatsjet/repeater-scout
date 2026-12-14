"""Confirms that a heard repeater is the listing Repeater Scout thinks it is,
by its CW ID, its voice ID or its CTCSS tone (ISC-15 to ISC-19, ISC-32).

  audio     reads 16-bit mono PCM and holds the shared DSP: decimation, Goertzel
  ctcss     the subaudible tone on a repeater's output
  cw        a CW (Morse) ID
  voice     a voice ID, transcribed by whisper.cpp
  callsign  callsigns in CW, transcript or plain text
  match     the rules that decide which listing was heard, and whether its tone may be written

Everything here is pure Python with no dependencies, cheap enough for one
Pi 5 core.
"""
