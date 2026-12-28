"""Build a whole new timeline in DaVinci Resolve: clips on several tracks, zooms,
slow motion, titles and video that shows only inside letters or a logo.

It writes the edit as a timeline file, and a script in Resolve imports that. The
script then sets what such a file cannot hold. No MCP code in here.
"""

import json
import xml.etree.ElementTree as ET
from fractions import Fraction
from pathlib import Path

import live
import timeline
from timeline import time

TEMPLATE = Path(__file__).with_name("resolve_scripts") / "build.lua"
BUILD_SECONDS = 60  # Importing many large clips takes a while.


def build(
    name: str, clips: list[dict], titles: list[dict], song_path: str | None = None, song_start: float = 0,
    new_project: str | None = None, fps: int = 30, size: tuple[int, int] = (1080, 1920),
) -> dict:
    """Make the timeline in Resolve. See Clip and Title in server.py for what each may hold."""
    for label in (name, new_project):
        if label is not None and (not label.strip() or set(label) & set(':/\\"\n')):
            raise ValueError('Names cannot be empty or contain a colon, slash or quote')
    items = check(clips, titles, fps, size)
    file = write(name, items, song_path, song_start, fps, size)
    placed = ", ".join(
        "{" + ", ".join([
            str(item["track"]), str(item["start_frame"]), str(item["end"]), text(item["blend"]),
            "true" if item.get("black_and_white") else "false", repr(float(item.get("grain", 0))),
            str(item.get("fade_in", 0)), str(item.get("fade_out", 0)), f"{{{crop_pixels(item, size)}}}",
            *([text(item[key]) for key in ("text", "font", "style")] if "text" in item else []),
            *([repr(float(item[key])) for key in ("size", "x", "y")] if "text" in item else []),
        ]) + "}" for item in items
    )
    project = live.run_script(TEMPLATE.read_text(encoding="utf-8"), {
        "NAME": text(name), "FILE": text(file.as_posix()),
        "NEW_PROJECT": "nil" if new_project is None else text(new_project),
        "FPS": str(fps), "WIDTH": str(size[0]), "HEIGHT": str(size[1]), "ITEMS": f"{{{placed}}}",
    }, BUILD_SECONDS)
    return {"project": project, "timeline": name, "clips": len(clips), "titles": len(titles),
            "frames": max(item["end"] for item in items), "fps": fps}


def crop_pixels(item: dict, size: tuple[int, int]) -> str:
    """The crop as Resolve's script counts it: pixels of the picture as fitted in the frame, before any zoom.

    A crop in the timeline file goes wrong for pictures of another shape than the frame.
    """
    if not any(item["crop"]):
        return ""
    width, height = (side * share for side, share in zip(size, item["shape"]))
    return ", ".join(repr(float(cut / 100 * side)) for cut, side in zip(item["crop"], (width, width, height, height)))


def text(value: str) -> str:
    """The value as a string in a Lua script. Lua reads these the way JSON writes them."""
    return json.dumps(value, ensure_ascii=False)


def check(clips: list[dict], titles: list[dict], fps: int, size: tuple[int, int]) -> list[dict]:
    """Every clip and title in order, with what the file needs, or an error that says what is wrong."""
    if fps not in (24, 25, 30, 50, 60):
        raise ValueError("fps must be 24, 25, 30, 50 or 60")
    if not clips:
        raise ValueError("An edit needs at least one clip")
    media = {path: timeline.probe(path) for path in {clip["path"] for clip in clips}}
    items = []
    for clip in clips:
        item = {"speed": 100, "track": 1, "x": 0, "y": 0, "zoom": 1, "from_seconds": 0, **clip}
        item["media"], item["label"] = media[clip["path"]], Path(clip["path"]).name
        if "size" not in item["media"]:
            raise ValueError(f"{item['label']} has no video")
        # Resolve's own setting for filling the frame does nothing on clips with a changed
        # speed, though it says it is on. So the zoom itself makes up the difference.
        fits = [frame / side for frame, side in zip(size, item["media"]["size"])]
        item["fill"] = 1 if item.get("whole_picture") else max(fits) / min(fits)
        item["shape"] = [side * min(fits) / frame for frame, side in zip(size, item["media"]["size"])]
        items.append(item)
    items += [{"track": 1, "x": 0, "y": 0, **title, "label": f'The title "{title["text"]}"'} for title in titles]

    for item in items:
        label = item["label"]
        item["end"] = item["start_frame"] + item["frames"]
        if item["start_frame"] < 0 or item["frames"] < 1:
            raise ValueError(f"{label} must start at frame 0 or later and last at least 1 frame")
        if item.get("zoom", 1) <= 0 or item.get("size", 1) <= 0:
            raise ValueError(f"{label}: zoom and size must be above 0")
        if min(fades := (item.get("fade_in", 0), item.get("fade_out", 0))) < 0 or sum(fades) > item["frames"]:
            raise ValueError(f"{label} lasts {item['frames']} frames, so its fades cannot take {sum(fades)}")
        if not 0 <= item.get("grain", 0) <= 1:
            raise ValueError(f"{label}: grain must be between 0 and 1")
        crop = item.get("crop") or {}
        item["crop"] = [crop.get(side, 0) for side in ("left", "right", "top", "bottom")]
        left, right, top, bottom = item["crop"]
        if min(item["crop"]) < 0 or left + right >= 100 or top + bottom >= 100:
            raise ValueError(f"{label}: the crop must leave some of the picture")
        if "media" in item and "seconds" in item["media"]:
            if not 1 <= item["speed"] <= 1000:
                raise ValueError(f"{label}: speed must be between 1 and 1000 percent")
            rate = item["media"]["rate"]
            item["speed"] = Fraction(str(item["speed"])) / 100
            item["source"] = Fraction(round(item["from_seconds"] * rate)) / rate
            needed = item["source"] + Fraction(item["frames"], fps) * item["speed"]
            if item["source"] < 0 or needed > item["media"]["seconds"] + Fraction(1, 20):
                raise ValueError(
                    f"{label} is {float(item['media']['seconds']):.2f} seconds long, "
                    f"but this needs {float(item['source']):.2f} to {float(needed):.2f}"
                )
    items.sort(key=lambda item: (item["track"], item["start_frame"]))
    tracks = sorted({item["track"] for item in items})
    if tracks != list(range(1, len(tracks) + 1)):
        raise ValueError(f"Tracks must be numbered from 1 with none left out, but these are used: {tracks}")
    for one, two in zip(items, items[1:]):
        if one["track"] == two["track"] and two["start_frame"] < one["end"]:
            raise ValueError(f"{one['label']} and {two['label']} overlap on track {one['track']}")

    # A shape hides the clips on the track above it, except inside its letters.
    for item in items:
        item["blend"] = "shape" if item.get("video_inside") else "normal"
    for item in items:
        below = [shape for shape in items if shape["blend"] == "shape" and shape["track"] == item["track"] - 1
                 and shape["start_frame"] < item["end"] and item["start_frame"] < shape["end"]]
        if below and item["blend"] == "normal":
            covered = sum(min(s["end"], item["end"]) - max(s["start_frame"], item["start_frame"]) for s in below)
            if covered < item["frames"]:
                raise ValueError(f"{item['label']} shows inside letters or a logo for only part of its length. Split it there")
            item["blend"] = "inside"
    for shape in items:
        if shape["blend"] == "shape" and not any(
            item["blend"] == "inside" and item["track"] == shape["track"] + 1
            and item["start_frame"] < shape["end"] and shape["start_frame"] < item["end"] for item in items
        ):
            raise ValueError(f"{shape['label']} has video_inside, so it needs a clip on track {shape['track'] + 1} at that time")
    return items


def write(name: str, items: list[dict], song_path: str | None, song_start: float, fps: int, size: tuple[int, int]) -> Path:
    """Write the timeline file. Track 1 is its main line, and the other tracks hang from that.

    Titles are left out. Scripts cannot change the kind that a file brings in, so
    build.lua adds them.
    """
    clips = [item for item in items if "path" in item]
    def frames(count: int) -> str:
        return time(Fraction(count, fps))

    total = max(item["end"] for item in items)
    root = ET.Element("fcpxml", version="1.10")
    resources = ET.SubElement(root, "resources")
    ET.SubElement(resources, "format", id="r0", frameDuration=frames(1), width=str(size[0]), height=str(size[1]))
    ids = {}
    for item in clips:
        if item["path"] in ids:
            continue
        info, number = item["media"], len(ids) + 1
        ids[item["path"]] = f"r{number}"
        ET.SubElement(
            resources, "format", id=f"f{number}", frameDuration=time(1 / info["rate"]) if "rate" in info else frames(1),
            width=str(info["size"][0]), height=str(info["size"][1]),
        )
        # The clip's own sound is left out, so only the song plays.
        ET.SubElement(
            resources, "asset", id=ids[item["path"]], name=item["label"], src=Path(item["path"]).resolve().as_uri(),
            start="0s", duration=time(info.get("seconds", 0)), hasVideo="1", format=f"f{number}",
        )

    event = ET.SubElement(ET.SubElement(root, "library"), "event", name=name)
    sequence = ET.SubElement(
        ET.SubElement(event, "project", name=name), "sequence", format="r0", duration=frames(total),
        tcStart="0s", tcFormat="NDF",
    )
    spine = ET.SubElement(sequence, "spine")

    # Fill track 1 with gaps, so every moment has something for the other tracks to hang from.
    line, position = [], 0
    for item in [item for item in clips if item["track"] == 1] + [{"start_frame": total}]:
        if item["start_frame"] > position:
            length = item["start_frame"] - position
            gap = ET.SubElement(spine, "gap", name="Gap", offset=frames(position), start="0s", duration=frames(length))
            line.append((position, Fraction(0), gap))
        if "end" in item:
            line.append((item["start_frame"], first_time(item), add(spine, item, ids, fps, size)))
            position = item["end"]
    for item in clips:
        if item["track"] > 1:
            start, base, parent = [entry for entry in line if entry[0] <= item["start_frame"]][-1]
            offset = base + Fraction(item["start_frame"] - start, fps)
            add(parent, item, ids, fps, size, lane=str(item["track"] - 1), offset=time(offset))
    if song_path:
        song = timeline.probe(song_path)
        length = min(Fraction(total, fps), Fraction(int((song.get("seconds", 0) - Fraction(song_start)) * fps + 1), fps))
        if song_start < 0 or length <= 0:
            raise ValueError("The song must start inside the audio file")
        ET.SubElement(
            resources, "asset", id="song", name=Path(song_path).name, src=Path(song_path).resolve().as_uri(),
            start="0s", duration=time(song["seconds"]), hasAudio="1", audioSources="1", audioChannels="2",
        )
        ET.SubElement(
            line[0][2], "asset-clip", ref="song", name=Path(song_path).name, lane="-1", offset=time(line[0][1]),
            start=frames(round(song_start * fps)), duration=time(length), audioRole="music",
        )
    order_children(root)
    return timeline.save(root, name)


def first_time(item: dict) -> Fraction:
    """Where the clip starts in its own time, which slow motion stretches."""
    return item["source"] / item["speed"] if "source" in item else Fraction(0)


def add(parent: ET.Element, item: dict, ids: dict, fps: int, size: tuple[int, int], **place: str) -> ET.Element:
    """Add one clip, with its speed, zoom and position."""
    start = first_time(item)
    common = {"name": item["label"], "offset": time(Fraction(item["start_frame"], fps)), "start": time(start),
              "duration": time(Fraction(item["frames"], fps)), **place}
    # A still image is wrapped in a clip too, or Resolve ignores its moves and fades.
    element = ET.SubElement(parent, "clip", format="f" + ids[item["path"]][1:], tcFormat="NDF", **common)
    if "source" in item:
        length = item["media"]["seconds"]
        if item["speed"] != 1:
            speed = ET.SubElement(element, "timeMap", frameSampling="floor")
            ET.SubElement(speed, "timept", time="0s", interp="linear", value="0s")
            ET.SubElement(speed, "timept", time=time(length / item["speed"]), interp="linear", value=time(length))

    # Resolve measures positions against the picture as it fits in the frame, before the zoom.
    # The file has them in percent of the frame's height, sideways too.
    def values(zoom, x, y) -> dict[str, str]:
        x, y = x / item["shape"][0], y / item["shape"][1]
        zoom *= item["fill"]
        return {"scale": f"{zoom:.6g} {zoom:.6g}", "position": f"{x * 100 / size[1]:.6g} {y * 100 / size[1]:.6g}"}

    first = values(item["zoom"], item["x"], item["y"])
    transform = ET.SubElement(element, "adjust-transform", anchor="0 0", rotation=f"{-item.get('rotate', 0):.6g}", **first)
    move = item.get("move")
    if move:
        ends = [move.get(key) for key in ("zoom", "x", "y")]
        last = values(*[item[key] if end is None else end for key, end in zip(("zoom", "x", "y"), ends)])
        begin, finish = move.get("start_frame") or 0, move.get("end_frame") or item["frames"]
        if not 0 <= begin < finish:
            raise ValueError(f"{item['label']}: the move must end after it starts")
        for key in ("scale", "position"):
            if first[key] != last[key]:
                param = ET.SubElement(transform, "param", name=key, value=first[key])
                keys = ET.SubElement(param, "keyframeAnimation")
                for at, value in ((begin, first[key]), (finish, last[key])):
                    ET.SubElement(keys, "keyframe", time=time(start + Fraction(at, fps)), value=value, curve="linear")
    fade_in, fade_out, length = item.get("fade_in", 0), item.get("fade_out", 0), item["frames"]
    if fade_in or fade_out:
        amount = ET.SubElement(ET.SubElement(element, "adjust-blend", amount="1"), "param", name="amount", value="1")
        keys = ET.SubElement(amount, "keyframeAnimation")
        points = {0: 0 if fade_in else 1, fade_in: 1, length - fade_out: 1, length: 0 if fade_out else 1}
        for at, value in points.items():
            ET.SubElement(keys, "keyframe", time=time(start + Fraction(at, fps)), value=str(value), curve="linear")
    shown = time(item["media"]["seconds"]) if "source" in item else common["duration"]
    ET.SubElement(element, "video", ref=ids[item["path"]], offset="0s", start="0s", duration=shown)
    return element


def order_children(root: ET.Element) -> None:
    """Put what hangs from a clip after the clip's own settings, as the format asks."""
    for element in root.iter():
        element[:] = sorted(element, key=lambda child: "lane" in child.attrib)
