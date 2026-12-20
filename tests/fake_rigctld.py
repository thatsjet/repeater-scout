"""Stand-ins for Hamlib's rigctl and rigctld 4.7.2, run as real programs so a
test drives the real driver. The wording of every answer is as captured from
the real ones on 2026-12-20.

    python3 fake_rigctld.py rigctl -l | -m N -u
    python3 fake_rigctld.py rigctld -m N -r RADIO.json -T ADDRESS -t PORT

The "radio" is the JSON file given as the serial device. It outlives rigctld,
as a radio does, and a test changes it to turn a knob or pull the power. Every
line received is added to RADIO.json.log with the band that was selected.

Like the real one, it answers a frequency read from memory until it's told
set_cache 0, sends Morse for a word it doesn't know that starts with b, and
goes silent, without exiting, when the radio does.
"""

from __future__ import annotations

import json
import os
import signal
import socket
import sys
import time
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "hamlib"

# command: (name, the band's field, how the answer labels it)
READS = {"f": ("get_freq", "freq", "Frequency: "), "r": ("get_rptr_shift", "shift", "Repeater Shift: "),
         "o": ("get_rptr_offs", "offset", "Repeater Offset: "), "c": ("get_ctcss_tone", "ctcss", "CTCSS Tone: "),
         "d": ("get_dcs_code", "dcs", "DCS Code: ")}
WRITES = {"F": ("set_freq", "freq"), "R": ("set_rptr_shift", "shift"), "O": ("set_rptr_offs", "offset"),
          "C": ("set_ctcss_tone", "ctcss"), "D": ("set_dcs_code", "dcs")}


def band(freq: int, **settings) -> dict:
    return {"freq": freq, "mode": "FM", "width": 12000, "shift": "None", "offset": 600000, "ctcss": 885, "dcs": 23,
            "TONE": 0, "TSQL": 0, "CSQL": 0, "squelch": 0} | settings


def radio(main: dict, second: dict | None = None, names=("Main", "Sub"), **settings) -> dict:
    """A radio's state. cannot: names of commands it doesn't have. refuses:
    names it says no to. ignores: names it accepts and does nothing about.
    silent_from: the first command it doesn't answer, and none after it."""
    bands = {names[0]: main} | ({names[1]: second} if second else {})
    return {"bands": bands, "selected": names[0], "reports_band": False, "ptt": 0, "answering": True,
            "cannot": [], "refuses": [], "ignores": [], "silent_from": None, "ignores_sigterm": False} | settings


def save(path: Path, state: dict) -> None:
    new = path.with_suffix(".new")
    new.write_text(json.dumps(state))
    os.replace(new, path)


def answer(path: Path, line: str, memory: dict) -> str | None:
    """The reply to one line, or None for silence. memory is what this rigctld remembers."""
    state = json.loads(path.read_text())
    with open(f"{path}.log", "a") as log:
        log.write(f"{state['selected']}\t{line}\n")
    wire, *args = line.removeprefix("+").split()
    now = state["bands"][state["selected"]]
    name = {"m": "get_mode", "M": "set_mode", "v": "get_vfo", "V": "set_vfo", "t": "get_ptt", "u": "get_func",
            "U": "set_func"}.get(wire) or (READS | WRITES).get(wire, (wire.lstrip("\\"),))[0]
    if name == state["silent_from"]:
        state["answering"] = False
        save(path, state)
    if not state["answering"]:
        return None
    head = f"{name}: {' '.join(args)}".rstrip()

    def reply(*values: str, code: int = 0) -> str:
        return "\n".join((head, *values, f"RPRT {code}")) + "\n"

    if name in state["cannot"] or " ".join((name, *args[:1])) in state["cannot"]:
        return reply(code=-11)
    if name in state["refuses"] or " ".join((name, *args[:1])) in state["refuses"]:
        return reply(code=-9)
    if name == "set_cache":
        memory["on"] = args != ["0"]
        return reply()
    if wire == "f" and memory.get("on", True):
        return reply(f"Frequency: {memory.setdefault('freq', now['freq'])}")
    if wire in READS:
        return reply(READS[wire][2] + str(now[READS[wire][1]]))
    if wire == "m":
        return reply(f"Mode: {now['mode']}", f"Passband: {now['width']}")
    if wire == "v":
        return reply(f"VFO: {state['selected']}") if state["reports_band"] else reply(code=-11)
    if wire == "t":
        return reply(f"PTT: {state['ptt']}")
    if name == "get_dcd":
        return reply(f"DCD: {now['squelch']}")
    if wire == "u":
        return reply(str(now[args[0]]))
    if wire == "V":
        if args[0] not in state["bands"]:
            return reply(code=-1)
        state["selected"] = args[0]
    elif wire == "M":
        now |= {"mode": args[0], "width": int(args[1]) or 12000}
    elif wire == "U":
        now[args[0]] = int(args[1])
    elif wire in WRITES:
        field = WRITES[wire][1]
        now[field] = args[0] if field == "shift" else int(args[0])
        memory["freq"] = now["freq"]
    elif wire.startswith("b"):
        return f"send_morse: {wire[1:]}\nRPRT -11\n"
    else:
        raise SystemExit(f"the driver sent something no test expects: {line}")
    if name not in state["ignores"]:
        save(path, state)
    return reply()


def rigctld(options: dict[str, str]) -> None:
    path = Path(options["-r"])
    with open(f"{path}.starts", "a") as starts:
        starts.write(" ".join(f"{k} {v}" for k, v in options.items() if k in ("-m", "-s", "-c")) + "\n")
    if json.loads(path.read_text())["ignores_sigterm"]:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    memory: dict = {}
    with socket.create_server((options["-T"], int(options["-t"]))) as server:
        while True:
            client, _ = server.accept()
            with client, client.makefile("r", encoding="ascii") as lines:
                for line in lines:
                    said = answer(path, line.strip(), memory)
                    if said is None:
                        time.sleep(3600)
                    client.sendall(said.encode("ascii"))


def main() -> None:
    program, *args = sys.argv[1:]
    if args == ["-l"]:
        print((FIXTURES / "models.txt").read_text(), end="")
        return
    if program == "rigctl":
        print((FIXTURES / f"caps_{args[1]}.txt").read_text(), end="")
        return
    rigctld(dict(zip(args[::2], args[1::2])))


if __name__ == "__main__":
    main()
