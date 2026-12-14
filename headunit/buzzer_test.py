"""Plays the five buzzer rhythms in turn, each named on the screen, so they
can be judged by ear over music before they're final (ISC-40). It loops until
you stop it with Ctrl-C.

With logic.py and main.py already on the board:
    mpremote run headunit/buzzer_test.py

To try a different rhythm, edit its numbers in logic.BENCH, copy logic.py to
the board, and run this again. Carry the ones you keep over to RHYTHMS in
scout/headunit.py; a test keeps the two equal.
"""

import time

import logic
from main import Buzzer, Panel

PLAYS = 3            # each rhythm plays this many times in a row
BETWEEN_MS = 1500    # silence between plays
NEXT_MS = 3000       # silence before the next rhythm


def play(buzzer, segments):
    for i, ms in enumerate(segments):
        buzzer.set(i % 2 == 0)
        time.sleep_ms(ms)
    buzzer.set(False)


def main():
    panel = Panel()
    buzzer = Buzzer()
    try:
        while True:
            for i, (_, _, _, segments) in enumerate(logic.BENCH):
                panel.draw(logic.bench_screen(i, PLAYS))
                for _ in range(PLAYS):
                    play(buzzer, segments)
                    time.sleep_ms(BETWEEN_MS)
                time.sleep_ms(NEXT_MS)
    finally:
        buzzer.set(False)


if __name__ == "__main__":
    main()
