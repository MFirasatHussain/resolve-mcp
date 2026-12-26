"""Find musical hits in an audio file and turn them into cut points.

Nothing in here knows about MCP. server.py wraps these functions as tools.
"""

import subprocess
from pathlib import Path

import imageio_ffmpeg
import numpy as np

SAMPLE_RATE = 22050
WINDOW = 1024
HOP = 256


def load_audio(path: str) -> np.ndarray:
    """Decode any audio or video file to mono samples."""
    if not Path(path).is_file():
        raise ValueError(f"No such file: {path}")
    result = subprocess.run(
        [
            imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-i", path,
            "-vn", "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "f32le", "-",
        ],
        # The MCP client talks to the server over stdin, so ffmpeg must not read it.
        stdin=subprocess.DEVNULL,
        capture_output=True,
    )
    samples = np.frombuffer(result.stdout, np.float32)
    if result.returncode or len(samples) < WINDOW * 8:
        detail = result.stderr.decode(errors="replace").strip()
        raise ValueError(f"Could not read audio from {path}. {detail}".strip())
    return samples


def find_hits(samples: np.ndarray, sensitivity: float = 1.0) -> list[dict]:
    """Return moments where the sound suddenly gets busier.

    sensitivity is how far above average a hit must be, in standard
    deviations. Lower values find more hits.
    """
    window = np.hanning(WINDOW)
    starts = range(0, len(samples) - WINDOW, HOP)
    spectrum = np.array([np.abs(np.fft.rfft(window * samples[s:s + WINDOW])) for s in starts])
    loudness = np.log1p(100 * spectrum)

    rise = np.maximum(np.diff(loudness, axis=0), 0).sum(axis=1)
    if rise.std() == 0:
        return []
    rise = (rise - rise.mean()) / rise.std()

    hits = []
    for i in range(3, len(rise) - 3):
        if rise[i] > sensitivity and rise[i] == rise[i - 3:i + 4].max():
            seconds = ((i + 1) * HOP + WINDOW / 2) / SAMPLE_RATE
            hits.append({"seconds": round(seconds, 3), "strength": round(float(rise[i]), 2)})
    return hits


def choose_cuts(hits: list[dict], clip_count: int, duration: float, min_gap: float = 0.25) -> list[float]:
    """Pick clip_count - 1 cut times, strongest hits first, at least min_gap apart."""
    chosen: list[float] = []
    for hit in sorted(hits, key=lambda h: -h["strength"]):
        if len(chosen) == clip_count - 1:
            break
        time = hit["seconds"]
        if all(abs(time - other) >= min_gap for other in [0.0, duration, *chosen]):
            chosen.append(time)
    return sorted(chosen)
