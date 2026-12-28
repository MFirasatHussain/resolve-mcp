"""Check comic.py on a generated video, without Resolve."""

import tempfile
from pathlib import Path

import numpy as np

import comic
import timeline
from test_build import make


def refused(reason: str, *arguments, **options) -> None:
    try:
        comic.make(*arguments, **options)
    except ValueError as error:
        assert reason in str(error), (reason, str(error))
    else:
        raise AssertionError(f"Expected a refusal: {reason}")


def pixels(path: str) -> np.ndarray:
    width, height = timeline.probe(path)["size"]
    data = comic.ffmpeg(["-i", path, "-f", "rawvideo", "-pix_fmt", "rgba", "-"])
    return np.frombuffer(data, np.uint8).reshape(height, width, 4)


def check_all() -> None:
    with tempfile.TemporaryDirectory() as place:
        folder = Path(place)
        video = make(folder / "video.mp4", "320x180", 1)

        whole = pixels(comic.make(video, str(folder / "whole.png"), 0.5))
        assert whole.shape == (180, 320, 4) and whole[..., 3].min() == 255, whole.shape

        # The left half, in two colors: nothing else is kept, and the only other color is the ink.
        half = [[(0, 0), (50, 0), (50, 100), (0, 100)]]
        piece = pixels(comic.make(video, str(folder / "half.png"), 0.5, half, ["#204080", "#FFE080"]))
        assert piece[:, :155, 3].min() == 255 and piece[:, 165:, 3].max() == 0, piece[90, :, 3]
        found = {tuple(color) for color in piece[:, :155, :3].reshape(-1, 3)}
        assert {(0x20, 0x40, 0x80), (0xFF, 0xE0, 0x80)} < found and len(found) == 3, found

        photo = str(folder / "photo.jpg")
        comic.ffmpeg(["-i", video, "-frames:v", "1", photo])
        assert pixels(comic.make(photo, str(folder / "from photo.png"))).shape == (180, 320, 4)

        new = str(folder / "new.png")
        refused("already a file", video, str(folder / "half.png"))
        refused("must be saved as a .png", video, str(folder / "new.jpg"))
        refused("No such folder", video, str(folder / "none" / "new.png"))
        refused("no picture at 9 seconds", video, new, 9)
        refused("at least two colors", video, new, colors=["#204080"])
        refused("at least two colors", video, new, colors=["red", "blue"])
        refused("at least three points", video, new, outlines=[[(0, 0), (50, 50)]])
        refused("outside the picture", video, new, outlines=[[(110, 0), (120, 0), (120, 50)]])
        refused("No such file", str(folder / "none.mp4"), new)
        assert not Path(new).exists()
