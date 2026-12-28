"""Check voice_app.py without a microphone, Whisper, a window or Resolve. Run by test_server.py."""

from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

import voice_app
import voice_look as look


def hear(*pieces: str) -> str:
    whisper = SimpleNamespace(transcribe=lambda *_, **__: ([SimpleNamespace(text=text) for text in pieces], None))
    try:
        return voice_app.speech_to_text(whisper, np.zeros(voice_app.RATE, "float32"))
    except ValueError as error:
        return str(error)


def check_all() -> None:
    assert hear(" Cut at 5", " and 12 seconds.") == "Cut at 5 and 12 seconds."
    assert hear("[BLANK_AUDIO]") == hear("(wind blowing)") == hear() != "" and "did not hear" in hear()

    assert voice_app.result_lines("Already done: cut at 5 seconds\nFailed: cut at 40 seconds: too late\nQuestion: Which one?\nStopped.") == [
        ("\u2713", look.GOOD, "Cut at 5 seconds"),
        ("\u2715", look.BAD, "Cut at 40 seconds: too late"),
        ("?", look.ASK, "Which one?"),
        ("", look.QUIET, "Stopped."),
    ]
    # Every picture has the right size, however much was said.
    for state in (voice_app.IDLE, voice_app.RECORDING, voice_app.WORKING):
        assert len(look.button(40, state, 0.5, 1)) == len(b"P6 40 40 255\n") + 40 * 40 * 3
    for count in (0, 1, 500):
        for live in (True, False):
            assert len(look.waveform(400, 72, 1.0, [1.0] * count, live)) == len(b"P6 400 72 255\n") + 400 * 72 * 3

    # Ollama is started only when it is not running, and other problems are shown as they are.
    for replies, started in [([None], 0), ([ValueError("Ollama did not answer"), None], 1)]:
        with patch("local_edit.ask_model", side_effect=replies), patch("time.sleep"):
            with patch("subprocess.Popen") as popen:
                voice_app.load_model()
        assert popen.call_count == started
    with patch("local_edit.ask_model", side_effect=ValueError("no such model")), patch("subprocess.Popen") as popen:
        try:
            voice_app.load_model()
        except ValueError as error:
            assert "no such model" in str(error) and not popen.called
        else:
            raise AssertionError("A missing model was hidden")


if __name__ == "__main__":
    check_all()
    print("Voice app checks passed")
