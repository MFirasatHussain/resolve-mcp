"""Start the server like Claude does and call its tools on a made-up click track.

Run with: .venv\\Scripts\\python test_server.py
"""

import asyncio
import subprocess
import sys
import tempfile
import wave
import xml.etree.ElementTree as ET
from pathlib import Path

import imageio_ffmpeg
import numpy as np
from mcp import Client, StdioServerParameters

import test_build
import test_comic
import test_live
import test_local_edit
import test_voice_app

SERVER = Path(__file__).with_name("server.py")
CLICKS = [0.5, 1.0, 1.75, 2.5, 3.25]


def write_click_track(path: Path) -> None:
    rate = 22050
    rng = np.random.default_rng(0)
    audio = rng.normal(0, 0.001, rate * 4)
    for time in CLICKS:
        start = int(time * rate)
        audio[start:start + 1000] += rng.normal(0, 0.5, 1000) * np.linspace(1, 0, 1000)
    with wave.open(str(path), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(rate)
        file.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())


def write_clip(path: Path, seconds: int) -> None:
    source = f"testsrc=size=108x192:rate=30:duration={seconds}"
    command = [imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-f", "lavfi", "-i", source, str(path)]
    subprocess.run(command, check=True, stdin=subprocess.DEVNULL)


async def check_timeline(client: Client, folder: Path, track: Path) -> None:
    clips = [folder / "one (1).mp4", folder / "two & three.mp4"]
    for clip in clips:
        write_clip(clip, 2)
    request = {
        "name": "resolve-mcp self test", "clip_paths": [str(clip) for clip in clips], "cut_frames": [24],
        "audio_path": str(track), "start_seconds": 0.7, "end_seconds": 2.7,
    }
    result = await client.call_tool("make_timeline", request)
    assert not result.is_error, result.content
    output = Path(result.structured_content["file"])
    try:
        root = ET.parse(output).getroot()
    finally:
        output.unlink()

    placed = root.findall(".//spine/asset-clip")
    assert [(c.get("name"), c.get("offset"), c.get("duration")) for c in placed] == [
        ("one (1).mp4", "0s", "4/5s"), ("two & three.mp4", "4/5s", "6/5s"),
    ]
    song = placed[0].find("asset-clip")
    assert (song.get("start"), song.get("duration")) == ("7/10s", "2s"), song.attrib

    for change, reason in [
        ({"cut_frames": [24, 40]}, "need 3 clips"),
        ({"cut_frames": [70]}, "Cuts must be in order"),
        ({"start_seconds": 0, "end_seconds": 4, "cut_frames": [30]}, "slot needs"),
        ({"clip_paths": [str(track), str(track)]}, "has no video"),
    ]:
        result = await client.call_tool("make_timeline", {**request, **change})
        assert result.is_error and reason in result.content[0].text, (reason, result.content)


async def main() -> None:
    params = StdioServerParameters(command=sys.executable, args=[str(SERVER)])
    with tempfile.TemporaryDirectory() as folder:
        track = Path(folder) / "clicks.wav"
        write_click_track(track)
        async with Client(params, read_timeout_seconds=30) as client:
            names = {tool.name for tool in (await client.list_tools()).tools}
            assert names == {
                "find_beats", "suggest_cuts", "make_timeline", "build_edit", "make_comic_picture",
                "cut_timeline", "cut_timeline_to_beat", "delete_clip", "trim_clip", "zoom_clip", "add_titles",
                "undo_edit",
            }, names

            result = await client.call_tool("find_beats", {"audio_path": str(track)})
            assert not result.is_error, result.content
            hits = [hit["seconds"] for hit in result.structured_content["hits"]]
            for click in CLICKS:
                assert min(abs(click - hit) for hit in hits) < 0.05, (click, hits)

            result = await client.call_tool("suggest_cuts", {"audio_path": str(track), "clip_count": 4})
            assert not result.is_error, result.content
            assert result.structured_content["cuts_found"] == 3, result.structured_content

            # Only the clicks at 1.0, 1.75 and 2.5 are inside this section.
            section = {"audio_path": str(track), "clip_count": 4, "start_seconds": 0.7, "end_seconds": 3.0}
            result = await client.call_tool("suggest_cuts", section)
            assert not result.is_error, result.content
            cuts = result.structured_content["cuts"]
            assert len(cuts) == 3, cuts
            for cut, click in zip(cuts, [1.0, 1.75, 2.5]):
                assert abs(cut["song_seconds"] - click) < 0.05, cuts
                assert abs(cut["edit_seconds"] - (click - 0.7)) < 0.05, cuts
                assert cut["edit_frame"] == round(cut["edit_seconds"] * 30), cuts

            for start, end in [(-1, 2), (1, 99), (3, 2), (1, 1.5)]:
                bad = {**section, "start_seconds": start, "end_seconds": end}
                result = await client.call_tool("suggest_cuts", bad)
                assert result.is_error and "second" in result.content[0].text, (start, end, result.content)

            result = await client.call_tool("find_beats", {"audio_path": "missing.mp3"})
            assert result.is_error and "No such file" in result.content[0].text, result.content

            await check_timeline(client, Path(folder), track)

            # Refused before it reaches Resolve, so this never edits a real timeline.
            result = await client.call_tool("cut_timeline", {"seconds": 0})
            assert result.is_error and "after the start" in result.content[0].text, result.content
            result = await client.call_tool("cut_timeline_to_beat", {"cut_seconds": [1, 2], "section_starts_at": -1})
            assert result.is_error and "after the start" in result.content[0].text, result.content
            result = await client.call_tool("delete_clip", {"seconds": -1})
            assert result.is_error and "inside the timeline" in result.content[0].text, result.content
            result = await client.call_tool("trim_clip", {"seconds": 5, "edge": "end", "remove_seconds": 0})
            assert result.is_error and "above 0" in result.content[0].text, result.content
            result = await client.call_tool("zoom_clip", {"seconds": 5, "zoom": 0})
            assert result.is_error and "between 0.1 and 10" in result.content[0].text, result.content
            late = {"titles": [{"text": "HI", "seconds": 1}], "section_starts_at": -2}
            result = await client.call_tool("add_titles", late)
            assert result.is_error and "0 seconds or later" in result.content[0].text, result.content
            result = await client.call_tool("undo_edit", {})
            assert result.is_error and "no edit to undo" in result.content[0].text, result.content
            missing = {"path": "missing.mov", "start_frame": 0, "frames": 30}
            result = await client.call_tool("build_edit", {"name": "test", "clips": [missing]})
            assert result.is_error and "No such file" in result.content[0].text, result.content

            clip, art = Path(folder) / "comic.mp4", Path(folder) / "comic.png"
            write_clip(clip, 1)
            request = {"path": str(clip), "output_path": str(art), "outlines": [[[10, 10], [90, 10], [50, 90]]]}
            result = await client.call_tool("make_comic_picture", request)
            assert not result.is_error and art.exists(), result.content
            result = await client.call_tool("make_comic_picture", request)
            assert result.is_error and "already a file" in result.content[0].text, result.content
    print("All checks passed. Hits found at:", hits)


test_build.check_all()
test_comic.check_all()
test_live.check_all()
test_local_edit.check_all()
test_voice_app.check_all()
asyncio.run(main())
