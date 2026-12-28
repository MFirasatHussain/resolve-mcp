"""Turn a moment of a video, or an image, into a comic-book picture. No MCP code in here.

It flattens the shading into a few tones, strengthens the colors, and adds ink
lines and printed dots. The picture keeps the shape of the video, so in build_edit
it covers its shot exactly when both have the same zoom and position.
"""

import re
import subprocess
from pathlib import Path

import imageio_ffmpeg
import numpy as np

import timeline

LONG_SIDE = 2560


def make(
    path: str, output: str, seconds: float = 0, outlines: list[list[tuple[float, float]]] | None = None,
    colors: list[str] | None = None,
) -> str:
    """Save the comic picture as a PNG and return its path.

    Outlines are in percent of the picture, from its top left. Only what is inside
    them is kept. Colors run from the shadows to the highlights and replace the real ones.
    """
    target = Path(output)
    if target.suffix.lower() != ".png":
        raise ValueError("The comic picture must be saved as a .png file")
    if target.exists():
        raise ValueError(f"There is already a file at {target}. Pick another name")
    if not target.parent.is_dir():
        raise ValueError(f"No such folder: {target.parent}")
    if colors is not None and (len(colors) < 2 or not all(re.fullmatch("#[0-9a-fA-F]{6}", color) for color in colors)):
        raise ValueError("Give at least two colors, written like #1E9A3C")
    if outlines is not None and (not outlines or any(len(points) < 3 for points in outlines)):
        raise ValueError("An outline needs at least three points")
    info = timeline.probe(path)
    if "size" not in info:
        raise ValueError(f"{Path(path).name} has no video")
    if not 0 <= seconds <= float(info.get("seconds", 0)):
        raise ValueError(f"{Path(path).name} has no picture at {seconds:g} seconds")

    share = min(1, LONG_SIDE / max(info["size"]))
    width, height = (round(side * share) for side in info["size"])
    picture = read(path, seconds, width, height)
    inside = np.ones((height, width)) if outlines is None else fill(outlines, width, height)
    rows, columns = np.flatnonzero(inside.any(1)), np.flatnonzero(inside.any(0))
    if not len(rows):
        raise ValueError("The outline is outside the picture")
    # Only the part that is kept needs work, and its size sets how thick the lines are.
    part = np.s_[rows[0]:rows[-1] + 1, columns[0]:columns[-1] + 1]
    result = np.zeros((height, width, 4))
    result[part][..., :3] = draw(picture[part], inside[part], colors, outlines is not None)
    result[..., 3] = blur(inside, 1)
    ffmpeg(["-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{width}x{height}", "-i", "-", "-frames:v", "1", str(target)],
           (result.clip(0, 1) * 255).astype(np.uint8).tobytes())
    return str(target)


def draw(picture: np.ndarray, inside: np.ndarray, colors: list[str] | None, contour: bool) -> np.ndarray:
    size = max(1, round(min(picture.shape[:2]) / 350))
    light = picture @ [0.3, 0.59, 0.11]
    low, high = np.percentile(light[inside > 0], (2, 98))
    light = ((light - low) / max(high - low, 0.02)).clip(0, 1) ** (1 if colors else 0.7)
    smooth = blur(light, 2 * size)

    rows, columns = np.mgrid[:picture.shape[0], :picture.shape[1]] / (4.5 * size)
    across, down = rows + columns, rows - columns
    dots = np.hypot(across - across.round(), down - down.round())
    if colors:
        steps = np.array([[int(color[at:at + 2], 16) / 255 for at in (1, 3, 5)] for color in colors])
        place = smooth * len(steps)
        level = place.astype(int).clip(0, len(steps) - 1)
        # Dots of the next color grow where the tone is close to it.
        level = np.where(dots < (place - level) * 0.6, level + 1, level).clip(0, len(steps) - 1)
        result = steps[level]
    else:
        color = picture / picture.max(2, keepdims=True).clip(0.02)
        middle = color.mean(2, keepdims=True)
        color = (middle + (color - middle) * 1.8).clip(0, 1)
        level = np.digitize(smooth, (0.3, 0.6))
        result = color * np.array([0.45, 0.78, 1])[level][..., None]
        result = np.where(((level == 1) & (dots < 0.33))[..., None], result * 0.7, result)
        result = np.where((level == 2)[..., None], result * 0.65 + np.array([1, 0.95, 0.8]) * 0.35, result)
    lines = blur(light, size) - blur(light, 4 * size) < -0.05
    ink = lines | (light < 0.1)
    if contour:
        ink |= blur(inside, 2 * size) < 0.8
    return np.where(ink[..., None], [0.03, 0.02, 0.05], result)


def fill(outlines: list[list[tuple[float, float]]], width: int, height: int) -> np.ndarray:
    """1 inside the outlines and 0 outside."""
    rows, columns = np.mgrid[:height, :width] + 0.5
    inside = np.zeros((height, width), bool)
    for points in outlines:
        corners = [(x / 100 * width, y / 100 * height) for x, y in points]
        shape = np.zeros_like(inside)
        for (x1, y1), (x2, y2) in zip(corners, corners[1:] + corners[:1]):
            if y1 != y2:
                shape ^= ((y1 > rows) != (y2 > rows)) & (columns < (x2 - x1) * (rows - y1) / (y2 - y1) + x1)
        inside |= shape
    return inside.astype(float)


def blur(values: np.ndarray, reach: int) -> np.ndarray:
    """Average over a square that goes this many pixels to each side, twice for a softer edge."""
    span = 2 * reach + 1
    for axis in (0, 1, 0, 1):
        padding = [(reach + 1, reach) if at == axis else (0, 0) for at in (0, 1)]
        total = np.pad(values, padding, mode="edge").cumsum(axis)
        values = (total.take(range(span, total.shape[axis]), axis) - total.take(range(total.shape[axis] - span), axis)) / span
    return values


def read(path: str, seconds: float, width: int, height: int) -> np.ndarray:
    # Seeking in a still image finds nothing, even at 0.
    seek = ["-ss", str(seconds)] if seconds else []
    data = ffmpeg([*seek, "-i", path, "-frames:v", "1",
                   "-vf", f"scale={width}:{height},bilateral=sigmaS=5:sigmaR=0.1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
    if len(data) != width * height * 3:
        raise ValueError(f"Could not read a picture at {seconds:g} seconds in {Path(path).name}")
    return np.frombuffer(data, np.uint8).reshape(height, width, 3) / 255


def ffmpeg(arguments: list[str], data: bytes | None = None) -> bytes:
    source = {"input": data} if data else {"stdin": subprocess.DEVNULL}
    done = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", *arguments], capture_output=True, **source)
    if done.returncode:
        raise ValueError(f"FFmpeg could not make the picture: {done.stderr.decode(errors='replace').strip()[-300:]}")
    return done.stdout
