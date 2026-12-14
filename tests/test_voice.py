"""Tests for scout/idconfirm/voice.py (ISC-16). A stand-in whisper-cli, a
shell script, proves the subprocess path anywhere; the real-binary test runs
only where whisper-cli and a model are installed. SCOUT_WHISPER_MODEL points
it at a model outside the default path."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scout.idconfirm.callsign import extract  # noqa: E402
from scout.idconfirm.voice import (Whisper, WhisperFailed, WhisperUnavailable,  # noqa: E402
                                   parse_transcript, transcribe)

STDOUT = "\n [BLANK_AUDIO]\n This is K X zero A B C repeater.\n (static) Kilo X-ray zero.\n"


class VoiceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.wav = self.tmp / "hearing.wav"
        self.wav.write_bytes(b"")
        self.model = self.tmp / "ggml-tiny.en.bin"
        self.model.write_bytes(b"")

    def fake_cli(self, body: str) -> Path:
        path = self.tmp / "whisper-cli"
        path.write_text("#!/bin/sh\n" + body)
        path.chmod(0o755)
        return path

    def test_defaults_and_command_line(self):
        w = Whisper()
        self.assertEqual(w.binary, Path.home() / "whisper.cpp/build/bin/whisper-cli")
        self.assertEqual(w.model, Path.home() / "whisper.cpp/models/ggml-tiny.en.bin")
        self.assertEqual(Whisper(Path("/w/cli"), Path("/m.bin"), threads=2).command(Path("/a.wav")),
                         ["/w/cli", "-m", "/m.bin", "-t", "2", "-nt", "-l", "en", "-f", "/a.wav"])

    def test_parse_joins_segments_and_drops_non_speech(self):
        self.assertEqual(parse_transcript(STDOUT), "This is K X zero A B C repeater. Kilo X-ray zero.")
        self.assertEqual(parse_transcript(" [BLANK_AUDIO]\n"), "")

    def test_transcribe_runs_the_cli_with_the_configured_arguments(self):
        args = self.tmp / "args"
        cli = self.fake_cli(f'echo "$@" > {args}\necho "whisper_init: loading" >&2\nprintf "{STDOUT}"\n')
        text = transcribe(self.wav, Whisper(cli, self.model, threads=3))
        self.assertEqual(args.read_text().split(), ["-m", str(self.model), "-t", "3", "-nt", "-l", "en",
                                                    "-f", str(self.wav)])
        self.assertEqual(text, "This is K X zero A B C repeater. Kilo X-ray zero.")
        self.assertEqual(extract(text)[0], "KX0ABC")

    def test_a_missing_binary_or_model_is_unavailable(self):
        with self.assertRaises(WhisperUnavailable):
            transcribe(self.wav, Whisper(self.tmp / "nope", self.model))
        with self.assertRaises(WhisperUnavailable):
            transcribe(self.wav, Whisper(self.fake_cli("exit 0\n"), self.tmp / "nope.bin"))

    def test_a_failing_or_hung_cli_fails_cleanly(self):
        with self.assertRaises(WhisperFailed):
            transcribe(self.wav, Whisper(self.fake_cli('echo "error: bad model" >&2\nexit 3\n'), self.model))
        with self.assertRaises(WhisperFailed):
            transcribe(self.wav, Whisper(self.fake_cli("sleep 5\n"), self.model, timeout_s=0.3))


class RealWhisperTest(unittest.TestCase):
    """Speaks a made-up callsign with macOS `say` and transcribes it with the
    real whisper-cli. Skipped where any piece is missing."""

    def test_a_spoken_callsign_comes_back(self):
        default = Whisper()
        binary = default.binary if default.binary.is_file() else Path(shutil.which("whisper-cli") or default.binary)
        model = Path(os.environ.get("SCOUT_WHISPER_MODEL", default.model))
        if not (binary.is_file() and model.is_file() and shutil.which("say")):
            self.skipTest("needs whisper-cli, a model and macOS say")
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp) / "id.wav"
            subprocess.run(["say", "-o", str(wav), "--data-format=LEI16@16000",
                            "This is kilo x-ray zero alpha bravo charlie repeater."], check=True)
            start = time.perf_counter()
            text = transcribe(wav, Whisper(binary, model))
            elapsed = time.perf_counter() - start
        self.assertIn("KX0ABC", extract(text), text)
        self.assertLess(elapsed, 30.0)


if __name__ == "__main__":
    unittest.main()
