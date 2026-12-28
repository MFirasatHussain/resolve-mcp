"""Draws the round button and the waveform for voice_app.py.

Tk cannot draw smooth curves, so they are drawn here as pictures, one number per pixel.
"""

from functools import lru_cache

import numpy as np

WINDOW, CLIP, LINE = "#0f1115", "#181b21", "#2a2e37"
TEXT, QUIET, GOOD, BAD, ASK, ACCENT = "#f4f2ee", "#8b909c", "#7fd1a0", "#ff8f87", "#f2c14e", "#ff6b4a"


def color(name: str) -> np.ndarray:
    return np.array([int(name[i:i + 2], 16) for i in (1, 3, 5)], "float32")


def paint(picture: np.ndarray, distance: np.ndarray, name: str, strength: float = 1) -> None:
    """Color the pixels where distance is below zero, with a soft edge one pixel wide."""
    cover = np.clip(0.5 - distance, 0, 1)[..., None] * strength
    picture += (color(name) - picture) * cover


def box(x, y, middle_x, middle_y, half_width, half_height, corner):
    """Distance in pixels from the edge of a box with round corners. Negative is inside."""
    far_x, far_y = abs(x - middle_x) - half_width + corner, abs(y - middle_y) - half_height + corner
    return np.hypot(np.maximum(far_x, 0), np.maximum(far_y, 0)) + np.minimum(np.maximum(far_x, far_y), 0) - corner


def blank(width: int, height: int) -> tuple:
    y, x = np.mgrid[0:height, 0:width].astype("float32") + 0.5
    return np.ones((height, width, 3), "float32") * color(WINDOW), x, y


def ppm(picture: np.ndarray) -> bytes:
    """The picture in a format Tk can read."""
    height, width, _ = picture.shape
    return b"P6 %d %d 255\n" % (width, height) + picture.clip(0, 255).astype("uint8").tobytes()


def button(size: int, state: str, turn: float = 0, loudness: float = 0, hover: bool = False) -> bytes:
    """A microphone, a stop square while recording, or a turning ring while working."""
    picture, x, y = blank(size, size)
    middle, radius = size / 2, size * 0.36
    away = np.hypot(x - middle, y - middle)
    unit = radius / 30
    if state == "working":
        paint(picture, away - radius, CLIP)
        ring = abs(away - radius + 3 * unit) - 1.6 * unit
        paint(picture, ring, LINE)
        angle = (np.arctan2(y - middle, x - middle) / (2 * np.pi) - turn) % 1
        paint(picture, np.where(angle > 0.7, ring, 9), ACCENT)
        return ppm(picture)
    if state == "recording":
        paint(picture, away - radius - size * 0.13 * min(1, loudness * 1.6), ACCENT, 0.28)
    paint(picture, away - radius, ACCENT)
    if hover:
        paint(picture, away - radius, "#ffffff", 0.12)
    if state == "recording":
        paint(picture, box(x, y, middle, middle, 8 * unit, 8 * unit, 2.5 * unit), "#ffffff")
        return ppm(picture)
    paint(picture, box(x, y, middle, middle - 4 * unit, 4.6 * unit, 9 * unit, 4.6 * unit), "#ffffff")
    cradle = abs(np.hypot(x - middle, y - middle + 2 * unit) - 9.4 * unit) - 1.2 * unit
    paint(picture, np.maximum(cradle, middle - y), "#ffffff")
    paint(picture, box(x, y, middle, middle + 10.6 * unit, 1.2 * unit, 3.2 * unit, unit), "#ffffff")
    paint(picture, box(x, y, middle, middle + 13.6 * unit, 5 * unit, 1.2 * unit, 1.2 * unit), "#ffffff")
    return ppm(picture)


@lru_cache(1)
def empty_clip(width: int, height: int, scale: float) -> tuple:
    picture, x, y = blank(width, height)
    edge = box(x, y, width / 2, height / 2, width / 2 - 1, height / 2 - 1, 10 * scale)
    paint(picture, edge, LINE)
    paint(picture, edge + 1.2 * scale, CLIP)
    return picture, x, y


def waveform(width: int, height: int, scale: float, levels: list[float], live: bool) -> bytes:
    """The voice as an audio clip. It fills from the left, then scrolls. While live, a playhead leads it."""
    picture, x, y = empty_clip(width, height, scale)
    picture = picture.copy()
    step, start = 5 * scale, 16 * scale
    shown = levels[-int((width - 2 * start) / step):]
    if shown:
        end = int(start + len(shown) * step)
        x, y, part = x[:, int(start):end], y[:, int(start):end], picture[:, int(start):end]
        column = np.floor((x[0] - start) / step).clip(0, len(shown) - 1)
        half = scale * 1.4 + np.array(shown, "float32")[column.astype(int)] * (height / 2 - 12 * scale)
        middle = (start + (column + 0.5) * step).astype("float32")
        bars = box(x, y, middle, height / 2, 1.4 * scale, half, 1.4 * scale)
        paint(part, bars, ACCENT if live else "#6d7380")
    if live:
        head, gap = int(start + (len(shown) + 0.3) * step), round(8 * scale)
        picture[gap:-gap, head:head + round(1.6 * scale)] = color(TEXT)
    return ppm(picture)
