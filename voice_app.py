"""Voice DaVinci: a small window that edits the open Resolve timeline by voice, all on this computer.

    .venv\\Scripts\\pythonw voice_app.py

Press the button (or the space bar), say an edit, and press again. Whisper turns the
speech into text, local_edit.py picks the edit, and server.py makes it in Resolve.
Recordings stay in memory and are never saved.
"""

import asyncio
import os
import queue
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path

import numpy as np
import sounddevice
from faster_whisper import WhisperModel
from mcp import Client, StdioServerParameters

import local_edit

WHISPER = os.environ.get("VOICE_DAVINCI_WHISPER", "base.en")
RATE = 16000  # samples a second, what Whisper needs
LONGEST_SECONDS = 30
# Whisper writes what this looks like, so it helps with editing words and digits.
HINT = "Cut at 5 and 12 seconds. Delete the clip at 8 seconds and leave the gap. Split track 2 at 1:15."
IDLE, RECORDING, WORKING = "#2563eb", "#b91c1c", "#6b7280"


class Microphone:
    def start(self) -> None:
        self.parts = []
        try:
            self.stream = sounddevice.InputStream(
                samplerate=RATE, channels=1, dtype="float32", callback=lambda data, *_: self.parts.append(data.copy()),
            )
            self.stream.start()
        except sounddevice.PortAudioError as error:
            raise ValueError(f"The microphone did not work: {error}") from error

    def stop(self) -> np.ndarray:
        self.stream.stop()
        self.stream.close()
        return np.concatenate(self.parts)[:, 0] if self.parts else np.zeros(0, "float32")


def speech_to_text(whisper: WhisperModel, sound: np.ndarray) -> str:
    pieces, _ = whisper.transcribe(sound, language="en", initial_prompt=HINT, vad_filter=True)
    # It writes sounds that are not speech as [BLANK_AUDIO] or (wind blowing).
    text = " ".join(re.sub(r"\[.*?\]|\(.*?\)", " ", " ".join(piece.text for piece in pieces)).split())
    if not text:
        raise ValueError("I did not hear anything. Try again, closer to the microphone")
    return text


def load_model() -> None:
    """Get FunctionGemma ready, so the first edit is fast. Starts Ollama if it is not running."""
    try:
        local_edit.ask_model("hello")
        return
    except ValueError as error:
        if "did not answer" not in str(error):
            raise
    try:
        subprocess.Popen(
            ["ollama", "serve"], creationflags=subprocess.CREATE_NO_WINDOW,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    except OSError as error:
        raise ValueError("Ollama is not installed, and it runs the model") from error
    for _ in range(10):
        time.sleep(1)
        try:
            local_edit.ask_model("hello")
            return
        except ValueError as error:
            problem = error
    raise problem


class Editor(threading.Thread):
    """Keeps the MCP server running and does one recording at a time. Answers go to the show function."""

    def __init__(self, show) -> None:
        super().__init__(daemon=True)
        self.show, self.recordings = show, queue.Queue()

    def run(self) -> None:
        try:
            asyncio.run(self.work())
        except Exception as error:
            self.show("problem", f"The editor stopped. Close this window and open it again. ({error})")

    async def work(self) -> None:
        python = str(Path(sys.executable).with_name("python.exe"))
        async with Client(StdioServerParameters(command=python, args=[str(local_edit.SERVER)])) as client:
            whisper = await asyncio.to_thread(WhisperModel, WHISPER, device="cpu", compute_type="int8", local_files_only=True)
            try:
                await asyncio.to_thread(load_model)
                self.show("ready", "Ready")
            except ValueError as error:
                self.show("problem", str(error))
            while True:
                sound = await asyncio.to_thread(self.recordings.get)
                try:
                    heard = await asyncio.to_thread(speech_to_text, whisper, sound)
                    self.show("heard", heard)
                    self.show("result", "\n".join(await local_edit.run_request(client, heard)))
                except ValueError as error:
                    self.show("problem", str(error))


class Window:
    def __init__(self) -> None:
        self.root = root = tk.Tk()
        root.title("Voice DaVinci")
        root.configure(bg="#111827", padx=20, pady=16)
        root.attributes("-topmost", True)  # Resolve comes to the front for each edit
        root.resizable(False, False)
        self.button = tk.Button(
            root, command=self.press, width=22, pady=14, font=("Segoe UI", 16, "bold"), fg="white",
            relief="flat", activeforeground="white", disabledforeground="white", takefocus=False,
        )
        self.button.pack(fill="x")
        tk.Frame(root, width=420, bg="#111827").pack()  # keeps the window one width
        self.heard = self.label("#f9fafb", 14, "Say, for example: cut at 5 and 12 seconds")
        self.result = self.label("#9ca3af", 11, "")
        root.bind("<space>", lambda _: self.press())
        self.microphone, self.messages, self.timer = Microphone(), queue.Queue(), None
        self.set("Getting ready...", WORKING)
        self.editor = Editor(lambda kind, text: self.messages.put((kind, text)))
        self.editor.start()
        self.check_messages()

    def label(self, color: str, size: int, text: str) -> tk.Label:
        label = tk.Label(
            self.root, text=text, fg=color, bg="#111827", font=("Segoe UI", size), wraplength=420, justify="left",
        )
        label.pack(anchor="w", pady=(12, 0))
        return label

    def set(self, text: str, color: str) -> None:
        self.state = color
        self.button.config(
            text=text, bg=color, activebackground=color, state="disabled" if color == WORKING else "normal",
        )

    def press(self) -> None:
        try:
            if self.state == IDLE:
                self.microphone.start()
                self.set("Listening... press to stop", RECORDING)
                self.timer = self.root.after(LONGEST_SECONDS * 1000, self.press)
            elif self.state == RECORDING:
                self.root.after_cancel(self.timer)
                self.set("Working...", WORKING)
                self.editor.recordings.put(self.microphone.stop())
        except ValueError as error:
            self.messages.put(("problem", str(error)))

    def check_messages(self) -> None:
        while not self.messages.empty():
            kind, text = self.messages.get()
            if kind == "heard":
                self.heard.config(text=f"“{text}”")
                self.result.config(text="Editing...", fg="#9ca3af")
                continue
            if kind != "ready":
                self.result.config(text=text, fg="#fca5a5" if kind == "problem" else "#86efac")
            self.set("Press and speak", IDLE)
        self.root.after(100, self.check_messages)


if __name__ == "__main__":
    # Without a console window there is nowhere to print, and some libraries expect one.
    sys.stdout, sys.stderr = sys.stdout or open(os.devnull, "w"), sys.stderr or open(os.devnull, "w")
    Window().root.mainloop()
