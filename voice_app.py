"""Voice DaVinci: a small window that edits the open Resolve timeline by voice, all on this computer.

    .venv\\Scripts\\pythonw voice_app.py

Press the button (or the space bar), say an edit, and press again. Whisper turns the
speech into text, local_edit.py picks the edit, and server.py makes it in Resolve.
Recordings stay in memory and are never saved.
"""

import asyncio
import ctypes
import os
import queue
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
import tkinter.font
from pathlib import Path

import numpy as np
import sounddevice
from faster_whisper import WhisperModel
from mcp import Client, StdioServerParameters

import local_edit
import voice_look as look

WHISPER = os.environ.get("VOICE_DAVINCI_WHISPER", "base.en")
RATE = 16000  # samples a second, what Whisper needs
LONGEST_SECONDS = 30
# Whisper writes what this looks like, so it helps with editing words and digits.
HINT = "Cut at 5 and 12 seconds. Delete the clip at 8 seconds and leave the gap. Split track 2 at 1:15. Delete the middle clip."
IDLE, RECORDING, WORKING = "idle", "recording", "working"


class Microphone:
    def start(self) -> None:
        self.parts = []
        try:
            self.stream = sounddevice.InputStream(
                samplerate=RATE, blocksize=RATE // 25, channels=1, dtype="float32",
                callback=lambda data, *_: self.parts.append(data.copy()),
            )
            self.stream.start()
        except sounddevice.PortAudioError as error:
            raise ValueError(f"The microphone did not work: {error}") from error

    def levels(self) -> list[float]:
        """How loud each moment was, from 0 to 1. The root makes quiet speech visible."""
        return [min(1.0, float(np.sqrt(np.sqrt((part ** 2).mean()) * 3))) for part in self.parts]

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
            talk = local_edit.Talk()
            while True:
                sound = await asyncio.to_thread(self.recordings.get)
                try:
                    heard = await asyncio.to_thread(speech_to_text, whisper, sound)
                    self.show("heard", heard)
                    self.show("result", "\n".join(await local_edit.run_request(client, heard, talk)))
                except ValueError as error:
                    self.show("problem", str(error))


def result_lines(text: str) -> list[tuple[str, str, str]]:
    """What local_edit.py reported, as (mark, color, words) to show."""
    lines = []
    for line in text.splitlines():
        start, _, rest = line.partition(": ")
        if start == "Question" and rest:
            lines.append(("?", look.ASK, rest))
        elif start in ("Done", "Already done", "Failed") and rest:
            mark, shade = ("\u2713", look.GOOD) if start != "Failed" else ("\u2715", look.BAD)
            lines.append((mark, shade, rest[0].upper() + rest[1:]))
        else:
            lines.append(("", look.QUIET, line))
    return lines


class Window:
    def __init__(self) -> None:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # sharp text on high-resolution screens
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("VoiceDaVinci")  # its own taskbar icon
        self.root = root = tk.Tk()
        self.scale = scale = root.winfo_fpixels("1i") / 96
        fonts = tkinter.font.families()
        self.font = next((f for f in ("Segoe UI Variable Text", "Segoe UI") if f in fonts), "Arial")
        root.title("Voice DaVinci")
        root.iconbitmap(default=str(Path(__file__).with_suffix(".ico")))
        root.configure(bg=look.WINDOW, padx=self.px(18), pady=self.px(16))
        root.attributes("-topmost", True)  # Resolve comes to the front for each edit
        root.resizable(False, False)
        root.geometry(f"+{self.px(40)}+{self.px(120)}")  # over the media pool, not the viewer or the timeline
        self.dark_title_bar()

        self.button_size, self.clip_size = self.px(92), (self.px(400), self.px(72))
        top = tk.Frame(root, bg=look.WINDOW)
        top.pack(anchor="w")
        self.button = tk.Label(top, bg=look.WINDOW, cursor="hand2", bd=0)
        self.button.pack(side="left")
        self.clip = tk.Label(top, bg=look.WINDOW, bd=0)
        self.clip.pack(side="left", padx=(self.px(6), 0))
        self.hint = tk.Label(top, bg=look.CLIP, fg=look.QUIET, font=(self.font, 11))
        self.heard = tk.Label(
            root, bg=look.WINDOW, fg=look.TEXT, font=(self.font, 13), justify="left", wraplength=self.px(484),
        )
        self.results = tk.Frame(root, bg=look.WINDOW)

        self.button.bind("<Button-1>", lambda _: self.press())
        self.button.bind("<Enter>", lambda _: self.point(True))
        self.button.bind("<Leave>", lambda _: self.point(False))
        root.bind("<space>", lambda _: self.press())
        self.microphone, self.messages, self.timer = Microphone(), queue.Queue(), None
        self.levels, self.hover = [], False
        self.set(WORKING, "Getting ready")
        self.editor = Editor(lambda kind, text: self.messages.put((kind, text)))
        self.editor.start()
        self.tick()

    def px(self, size: float) -> int:
        return round(size * self.scale)

    def dark_title_bar(self) -> None:
        self.root.update_idletasks()
        window, on = ctypes.windll.user32.GetParent(self.root.winfo_id()), ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(window), 20, ctypes.byref(on), 4)

    def point(self, hover: bool) -> None:
        self.hover = hover
        self.draw()

    def draw(self) -> None:
        loudness = max(self.levels[-4:], default=0)
        self.button.image = tk.PhotoImage(data=look.button(
            self.button_size, self.state, time.monotonic() * 0.9, loudness, self.hover,
        ))
        self.clip.image = tk.PhotoImage(data=look.waveform(
            *self.clip_size, self.scale, self.levels, self.state == RECORDING,
        ))
        self.button.config(image=self.button.image)
        self.clip.config(image=self.clip.image)

    def set(self, state: str, hint: str = "") -> None:
        """Change what the window is doing. The hint sits in the empty clip."""
        self.state = state
        self.button.config(cursor="arrow" if state == WORKING else "hand2")
        self.hint.config(text=hint)
        if hint:
            self.hint.place(in_=self.clip, relx=0.5, rely=0.5, anchor="center")
        else:
            self.hint.place_forget()
        self.draw()

    def show_heard(self, text: str) -> None:
        self.heard.config(text=text)
        self.heard.pack(anchor="w", padx=self.px(10), pady=(self.px(12), 0))

    def show_results(self, lines: list[tuple[str, str, str]]) -> None:
        for old in self.results.winfo_children():
            old.destroy()
        for mark, shade, words in lines:
            row = tk.Frame(self.results, bg=look.WINDOW)
            row.pack(anchor="w", pady=(self.px(3), 0))
            if mark:
                tk.Label(row, text=mark, bg=look.WINDOW, fg=shade, font=(self.font, 11, "bold")).pack(side="left", anchor="n")
            tk.Label(
                row, text=words, bg=look.WINDOW, fg=look.TEXT if shade == look.GOOD else shade,
                font=(self.font, 11), justify="left", wraplength=self.px(450),
            ).pack(side="left", padx=(self.px(4) if mark else 0, 0))
        self.results.pack(anchor="w", padx=self.px(10), pady=(self.px(8), self.px(4)))

    def press(self) -> None:
        try:
            if self.state == IDLE:
                self.microphone.start()
                self.levels = []
                self.heard.pack_forget()
                self.results.pack_forget()
                self.set(RECORDING)
                self.timer = self.root.after(LONGEST_SECONDS * 1000, self.press)
            elif self.state == RECORDING:
                self.root.after_cancel(self.timer)
                self.levels = self.microphone.levels()
                self.set(WORKING)
                self.editor.recordings.put(self.microphone.stop())
        except ValueError as error:
            self.messages.put(("problem", str(error)))

    def tick(self) -> None:
        """Thirty times a second: show news from the editor and keep the pictures moving."""
        while not self.messages.empty():
            kind, text = self.messages.get()
            if kind == "heard":
                self.show_heard(text)
                continue
            if kind == "problem":
                self.show_results([("", look.BAD, text)])
            elif kind == "result":
                self.show_results(result_lines(text))
            self.set(IDLE)
        if self.state == RECORDING:
            self.levels = self.microphone.levels()
        if self.state != IDLE:
            self.draw()
        self.root.after(33, self.tick)


if __name__ == "__main__":
    # Without a console window there is nowhere to print, and some libraries expect one.
    sys.stdout, sys.stderr = sys.stdout or open(os.devnull, "w"), sys.stderr or open(os.devnull, "w")
    Window().root.mainloop()
