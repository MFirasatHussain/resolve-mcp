"""Check the timeline files and refusals of build.py, without Resolve."""

import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import imageio_ffmpeg

import build


def make(path: Path, size: str, seconds: int | None = None) -> str:
    """A generated video, or a still image when it has no length."""
    source = f"testsrc=size={size}:rate=60" + (f":duration={seconds}" if seconds else "")
    command = [imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-y", "-f", "lavfi", "-i", source]
    subprocess.run([*command, *([] if seconds else ["-frames:v", "1"]), str(path)], check=True, stdin=subprocess.DEVNULL)
    return str(path)


def refused(reason: str, clips: list[dict], titles: list[dict] = (), **options) -> None:
    try:
        build.build("test", clips, list(titles), **options)
    except ValueError as error:
        assert reason in str(error), (reason, str(error))
    else:
        raise AssertionError(f"Expected a refusal: {reason}")


def check_all() -> None:
    # Anything that would reach Resolve is a mistake in here.
    real, build.live.run_script = build.live.run_script, None
    try:
        with tempfile.TemporaryDirectory() as folder:
            check(Path(folder))
    finally:
        build.live.run_script = real


def check(folder: Path) -> None:
    wide, logo = make(folder / "wide.mp4", "192x108", 4), make(folder / "logo.png", "108x192")
    clip = {"path": wide, "start_frame": 0, "frames": 30}
    word = {"text": 'Say "hi"', "start_frame": 0, "frames": 30, "font": "Arial", "style": "Bold", "size": 0.3, "video_inside": True}

    refused("overlap on track 1", [clip, {**clip, "start_frame": 29}])
    refused("but this needs 3.50 to 4.50", [{**clip, "from_seconds": 3.5}])
    refused("none left out", [{**clip, "track": 2}])
    refused("needs a clip on track 2", [{**clip, "start_frame": 40}], [word])
    refused("for only part of its length", [{**clip, "track": 2, "frames": 40}], [word])
    refused("zoom and size must be above 0", [{**clip, "zoom": 0}])
    refused("the move must end after it starts", [{**clip, "move": {"zoom": 2, "start_frame": 9, "end_frame": 9}}])
    refused("the crop must leave some", [{**clip, "crop": {"left": 60, "right": 40}}])
    refused("its fades cannot take 31", [{**clip, "fade_in": 20, "fade_out": 11}])
    refused("its fades cannot take 40", [clip], [{**word, "track": 2, "video_inside": False, "fade_in": 40}])
    refused("grain must be between", [{**clip, "grain": 2}])
    refused("speed must be", [{**clip, "speed": 0}])
    refused("at least one clip", [])
    refused("Names cannot", [clip], new_project="a:b")
    refused("fps must be", [clip], fps=29)
    refused("No such file", [{**clip, "path": str(folder / "none.mp4")}])

    size = (1080, 1920)
    items = build.check([
        {**clip, "track": 2},
        {"path": logo, "start_frame": 30, "frames": 10, "video_inside": True},
        {**clip, "start_frame": 30, "frames": 10, "track": 2, "from_seconds": 1, "speed": 50},
        {**clip, "start_frame": 50, "x": 108, "y": 192, "move": {"zoom": 2, "end_frame": 15}},
        {**clip, "start_frame": 90, "from_seconds": 1, "rotate": 20, "crop": {"left": 9, "top": 30}, "fade_in": 15},
    ], [word], 30, size)
    assert [(item["track"], item["start_frame"], item["blend"]) for item in items] == [
        (1, 0, "shape"), (1, 30, "shape"), (1, 50, "normal"), (1, 90, "normal"), (2, 0, "inside"), (2, 30, "inside"),
    ]
    file = build.write("resolve-mcp self test", items, None, 0, 30, size)
    try:
        spine = ET.parse(file).getroot().find(".//spine")
    finally:
        file.unlink()
    # Titles are added later in Resolve, so the first word is still a gap here.
    assert [(part.tag, part.get("offset"), part.get("duration")) for part in spine] == [
        ("gap", "0s", "1s"), ("video", "1s", "1/3s"), ("gap", "4/3s", "1/3s"), ("clip", "5/3s", "1s"),
        ("gap", "8/3s", "1/3s"), ("clip", "3s", "1s"),
    ]
    slow = spine[1].find("clip")
    # At half speed, 1 second into the file is 2 seconds into the slowed clip.
    assert (slow.get("lane"), slow.get("start"), slow.get("duration")) == ("1", "2s", "1/3s"), slow.attrib
    assert [point.get("value") for point in slow.iter("timept")] == ["0s", "4s"]
    moving = spine[3].find("adjust-transform")
    # Filling a vertical frame with a wide clip takes a zoom of 16/9 x 16/9.
    assert moving.get("scale") == "3.16049 3.16049", moving.attrib
    assert moving.get("position") == "5.625 31.6049", moving.attrib
    keys = [(key.get("time"), key.get("value")) for key in moving.iter("keyframe")]
    assert keys == [("0s", "3.16049 3.16049"), ("1/2s", "6.32099 6.32099")], keys
    look = spine[5]
    assert look.find("adjust-transform").get("rotation") == "-20"
    # In a frame 1080 wide, the whole 16:9 picture is 607.5 high.
    crop = next(item for item in items if any(item["crop"]))
    assert [round(float(cut), 2) for cut in build.crop_pixels(crop, size).split(", ")] == [97.2, 0, 182.25, 0]
    keys = [(key.get("time"), key.get("value")) for key in look.find("adjust-blend").iter("keyframe")]
    assert keys == [("1s", "0"), ("3/2s", "1"), ("2s", "1")], keys
