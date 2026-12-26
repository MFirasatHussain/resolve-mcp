"""Start the server like Claude does and call its tools on a made-up click track.

Run with: .venv\\Scripts\\python test_server.py
"""

import asyncio
import sys
import tempfile
import wave
from pathlib import Path

import numpy as np
from mcp import Client, StdioServerParameters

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


async def main() -> None:
    params = StdioServerParameters(command=sys.executable, args=[str(SERVER)])
    with tempfile.TemporaryDirectory() as folder:
        track = Path(folder) / "clicks.wav"
        write_click_track(track)
        async with Client(params, read_timeout_seconds=30) as client:
            names = {tool.name for tool in (await client.list_tools()).tools}
            assert names == {"find_beats", "suggest_cuts"}, names

            result = await client.call_tool("find_beats", {"audio_path": str(track)})
            assert not result.is_error, result.content
            hits = [hit["seconds"] for hit in result.structured_content["hits"]]
            for click in CLICKS:
                assert min(abs(click - hit) for hit in hits) < 0.05, (click, hits)

            result = await client.call_tool("suggest_cuts", {"audio_path": str(track), "clip_count": 4})
            assert not result.is_error, result.content
            assert result.structured_content["cuts_found"] == 3, result.structured_content

            result = await client.call_tool("find_beats", {"audio_path": "missing.mp3"})
            assert result.is_error and "No such file" in result.content[0].text, result.content
    print("All checks passed. Hits found at:", hits)


asyncio.run(main())
