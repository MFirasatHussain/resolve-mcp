"""Write an edit as an FCPXML timeline file that DaVinci Resolve can import.

Nothing in here knows about MCP. server.py wraps write_timeline as a tool.
"""

import re
import subprocess
import xml.etree.ElementTree as ET
from fractions import Fraction
from pathlib import Path

import imageio_ffmpeg

OUTPUT_FOLDER = Path(__file__).with_name("timelines")
IMAGES = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".bmp")

# Phones rarely record at an exact rate, so each clip is given the nearest standard one.
STANDARD_RATES = [
    Fraction(24000, 1001), Fraction(24), Fraction(25), Fraction(30000, 1001),
    Fraction(30), Fraction(50), Fraction(60000, 1001), Fraction(60),
]


def probe(path: str) -> dict:
    """Read a media file's length and, if it has video, its size and frame rate.

    A still image has only a size.
    """
    if not Path(path).is_file():
        raise ValueError(f"No such file: {path}")
    text = subprocess.run(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-i", path],
        stdin=subprocess.DEVNULL,
        capture_output=True,
    ).stderr.decode(errors="replace")

    if path.lower().endswith(IMAGES):
        size = re.search(r"Video: .*?, (\d+)x(\d+)", text)
        if not size:
            raise ValueError(f"Could not read {path}")
        return {"size": (int(size[1]), int(size[2]))}
    length = re.search(r"Duration: (\d+):(\d+):(\d+\.\d+)", text)
    if not length:
        raise ValueError(f"Could not read {path}")
    hours, minutes, seconds = length.groups()
    info = {"seconds": int(hours) * 3600 + int(minutes) * 60 + Fraction(seconds)}

    video = re.search(r"Video: .*?, (\d+)x(\d+).*? ([\d.]+) tbr", text)
    if video:
        width, height = int(video[1]), int(video[2])
        # Phones store upright video sideways, plus a note to rotate it.
        if re.search(r"rotation of -?(90|270)\.", text):
            width, height = height, width
        info["size"] = (width, height)
        # iPhones count in 600ths of a second, which only whole rates fit. Resolve goes by that too.
        whole = " 600 tbn" in text
        rates = [rate for rate in STANDARD_RATES if rate.denominator == 1 or not whole]
        info["rate"] = min(rates, key=lambda rate: abs(rate - Fraction(video[3])))
    return info


def time(value: Fraction) -> str:
    """FCPXML writes times as exact fractions of a second."""
    value = Fraction(value)
    return f"{value.numerator}/{value.denominator}s" if value.denominator > 1 else f"{value.numerator}s"


def write_timeline(
    name: str,
    clip_paths: list[str],
    cut_frames: list[int],
    song_path: str,
    song_start: float,
    song_end: float,
    fps: int,
    size: tuple[int, int],
) -> dict:
    """Lay the clips end to end, changing clip at each cut, with the song underneath."""
    if len(clip_paths) != len(cut_frames) + 1:
        raise ValueError(f"{len(cut_frames)} cuts need {len(cut_frames) + 1} clips, but got {len(clip_paths)}")
    if fps not in (24, 25, 30, 50, 60):
        raise ValueError("fps must be 24, 25, 30, 50 or 60")

    song = probe(song_path)
    if song_start < 0 or song_end > float(song["seconds"]) + 0.05:
        raise ValueError(f"The section must be inside the song, which is {float(song['seconds']):.2f} seconds long")
    total = round((song_end - song_start) * fps)
    edges = [0, *cut_frames, total]
    if any(end <= start for start, end in zip(edges, edges[1:])):
        raise ValueError(f"Cuts must be in order and between frames 1 and {total - 1}")

    media = {path: probe(path) for path in clip_paths}
    for path, start, end in zip(clip_paths, edges, edges[1:]):
        if "rate" not in media[path]:
            raise ValueError(f"{path} has no video")
        needed = Fraction(end - start, fps)
        if media[path]["seconds"] < needed:
            raise ValueError(
                f"{Path(path).name} is {float(media[path]['seconds']):.2f} seconds long, "
                f"but its slot needs {float(needed):.2f}. Use a longer clip there"
            )

    root = ET.Element("fcpxml", version="1.8")
    resources = ET.SubElement(root, "resources")
    ET.SubElement(
        resources, "format", id="r0", frameDuration=time(Fraction(1, fps)),
        width=str(size[0]), height=str(size[1]),
    )
    ids = {}
    for number, (path, info) in enumerate(media.items(), 1):
        ids[path] = f"r{number}"
        ET.SubElement(
            resources, "format", id=f"f{number}", frameDuration=time(1 / info["rate"]),
            width=str(info["size"][0]), height=str(info["size"][1]),
        )
        # The clip's own sound is left out, so only the song plays.
        ET.SubElement(
            resources, "asset", id=ids[path], name=Path(path).name, src=Path(path).resolve().as_uri(),
            start="0s", duration=time(info["seconds"]), hasVideo="1", format=f"f{number}",
        )
    ET.SubElement(
        resources, "asset", id="song", name=Path(song_path).name, src=Path(song_path).resolve().as_uri(),
        start="0s", duration=time(song["seconds"]), hasAudio="1", audioSources="1", audioChannels="2",
    )

    event = ET.SubElement(ET.SubElement(root, "library"), "event", name=name)
    project = ET.SubElement(event, "project", name=name)
    sequence = ET.SubElement(
        project, "sequence", format="r0", duration=time(Fraction(total, fps)), tcStart="0s", tcFormat="NDF",
    )
    spine = ET.SubElement(sequence, "spine")
    for path, start, end in zip(clip_paths, edges, edges[1:]):
        clip = ET.SubElement(
            spine, "asset-clip", ref=ids[path], name=Path(path).name, offset=time(Fraction(start, fps)),
            start="0s", duration=time(Fraction(end - start, fps)),
        )
        if start == 0:
            ET.SubElement(
                clip, "asset-clip", ref="song", name=Path(song_path).name, lane="-1", offset="0s",
                start=time(Fraction(round(song_start * fps), fps)), duration=time(Fraction(total, fps)),
                audioRole="music",
            )

    output = save(root, name)
    return {"file": str(output), "clips": len(clip_paths), "frames": total, "fps": fps}


def save(root: ET.Element, name: str) -> Path:
    """Write the file under a name that is not taken yet."""
    OUTPUT_FOLDER.mkdir(exist_ok=True)
    stem = re.sub(r"[^\w\- ]+", "", name).strip() or "timeline"
    output = OUTPUT_FOLDER / f"{stem}.fcpxml"
    number = 2
    while output.exists():
        output = OUTPUT_FOLDER / f"{stem} {number}.fcpxml"
        number += 1
    ET.indent(root)
    body = ET.tostring(root, encoding="unicode")
    output.write_text(f'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n{body}\n', encoding="utf-8")
    return output
