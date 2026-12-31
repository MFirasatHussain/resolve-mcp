"""Test live edits in the real DaVinci Resolve, inside a throwaway project.

Run with: D:/resolve-mcp/.venv/Scripts/python.exe live_check.py
With --local it instead checks local_edit.py, which needs Ollama and voice-davinci-gemma.

It never edits the user's work. If one of their projects is open it stops
with exit code 3 and changes nothing. Otherwise it makes a project named
"resolve-mcp test ...", fills it with generated clips, makes real edits there
and compares the timeline with what it should be.

Scripts in free Resolve cannot write files, so a script reports back by
renaming the test timeline, whose name can be read above the viewer.
"""

import asyncio
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import imageio_ffmpeg
import numpy as np
from mcp import Client, StdioServerParameters

import build
import live
import local_edit
import server
from live import uia

PREFIX = "resolve-mcp test "
TITLE = "DaVinci Resolve - "
RESOLVE = r"C:\Program Files\Blackmagic Design\DaVinci Resolve\Resolve.exe"
MEDIA = Path(tempfile.gettempdir()) / "resolve-mcp live check"
FPS, CLIP_SECONDS = 24, 6
api = live.comtypes.client.CreateObject(uia.CUIAutomation, interface=uia.IUIAutomation)


class UserIsWorking(Exception):
    pass


def window(class_name: str):
    return api.GetRootElement().FindFirst(
        uia.TreeScope_Children, api.CreatePropertyCondition(uia.UIA_ClassNamePropertyId, class_name)
    )


def wait(find, seconds: float, what: str):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        found = find()
        if found:
            return found
        time.sleep(0.2)
    raise RuntimeError(f"Timed out waiting for {what}")


def control(parent, id_ending: str, inside: str = ""):
    items = parent.FindAll(uia.TreeScope_Descendants, api.CreateTrueCondition())
    for index in range(items.Length):
        try:
            name = items.GetElement(index).CurrentAutomationId
        except live.comtypes.COMError:
            continue  # It went away while the window was redrawn, such as after a render.
        if name.endswith(id_ending) and inside in name:
            return items.GetElement(index)
    return None


def press(button) -> None:
    button.GetCurrentPattern(uia.UIA_InvokePatternId).QueryInterface(uia.IUIAutomationInvokePattern).Invoke()


def require_test_project() -> live.Resolve:
    """Call this right before anything that edits."""
    resolve = live.Resolve()
    project = resolve.window.CurrentName.removeprefix(TITLE)
    if not project.startswith(PREFIX):
        raise UserIsWorking(f"'{project}' is open in Resolve, so nothing was touched")
    return resolve


def open_test_project() -> bool:
    """Get a test project open. Returns whether this started Resolve."""
    main, manager = window("UiMainWindowImp"), window("ProjectManager::UiProjectManagerDialogImp")
    if main:
        require_test_project()
        return False
    started = not manager
    if started:
        running = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq Resolve.exe"], stdin=subprocess.DEVNULL, capture_output=True, text=True
        ).stdout
        if "Resolve.exe" in running:
            raise UserIsWorking("Resolve is running but not ready, so it was left alone")
        subprocess.Popen([RESOLVE], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        def first_window():
            return window("ProjectManager::UiProjectManagerDialogImp") or window("UiMainWindowImp")

        wait(first_window, 90, "Resolve to open")
        time.sleep(3)
        if window("UiMainWindowImp"):
            require_test_project()
            return True
        manager = window("ProjectManager::UiProjectManagerDialogImp")
    press(control(manager, "btnAddProject"))
    dialog = wait(lambda: window("UiNewProjectOptionsDlgImp"), 10, "the New Project dialog")
    box = control(dialog, "lineEdit_ProjectName")
    box.GetCurrentPattern(uia.UIA_ValuePatternId).QueryInterface(uia.IUIAutomationValuePattern).SetValue(
        PREFIX + time.strftime("%Y-%m-%d %H%M%S")
    )
    press(control(dialog, "pushButton_Create"))
    wait(lambda: window("UiMainWindowImp"), 30, "the test project")
    time.sleep(3)
    require_test_project()
    return started


def timeline_name() -> str:
    main = window("UiMainWindowImp")
    # With two viewers open, the source viewer has a title too.
    title = control(main, "cbboxTitle", inside="widgetEditTimelinePlayer") if main else None
    return title.CurrentName if title else ""


def run(lua: str, seconds: float = 8) -> str:
    """Run Lua in the test project. Its report() text is returned."""
    resolve = require_test_project()
    token = str(time.monotonic_ns())
    script = f"""
local project = resolve:GetProjectManager():GetCurrentProject()
if project:GetName():sub(1, {len(PREFIX)}) ~= "{PREFIX}" then return end
local text = ""
local function report(value) text = tostring(value) end
local ok, problem = pcall(function() {lua} end)
if not ok then text = "ERROR " .. tostring(problem):match("[^\\n]*$") end
-- Resolve refuses names with a colon, without saying so.
text = text:gsub("[^%w%-%., ]", "_"):sub(-200)
project:GetCurrentTimeline():SetName("{token} " .. text .. " end")
"""
    live.SCRIPT.write_text(script, encoding="utf-8")
    try:
        resolve.press("Workspace", "Scripts", live.SCRIPT.stem)
        wait(lambda: timeline_name().startswith(token), seconds, "the script to report")
        time.sleep(live.SETTLE_SECONDS)
    finally:
        live.SCRIPT.write_text(live.IDLE, encoding="utf-8")
    text = timeline_name().removeprefix(token).removesuffix("end").strip()
    if text.startswith("ERROR"):
        raise RuntimeError(text)
    return text


def build_timeline() -> None:
    """Make a new timeline of three clips with sound, end to end on track 1."""
    MEDIA.mkdir(exist_ok=True)
    paths = []
    for number, tone in enumerate((440, 660, 880), 1):
        path = MEDIA / f"test clip {number}.mp4"
        paths.append(path.as_posix())
        if not path.exists():
            subprocess.run(
                [
                    imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error",
                    "-f", "lavfi", "-i", f"testsrc=size=640x360:rate={FPS}:duration={CLIP_SECONDS}",
                    "-f", "lavfi", "-i", f"sine=frequency={tone}:duration={CLIP_SECONDS}",
                    # Free Resolve shows no picture for the default color format.
                    "-pix_fmt", "yuv420p", str(path),
                ],
                check=True, stdin=subprocess.DEVNULL,
            )
    files = ", ".join(f'"{path}"' for path in paths)
    count = run(f"""
        local pool = project:GetMediaPool()
        local clips = pool:ImportMedia({{{files}}})
        local timeline = pool:CreateTimelineFromClips("{time.monotonic_ns()}", clips)
        project:SetCurrentTimeline(timeline)
        resolve:OpenPage("edit")
        report(#timeline:GetItemListInTrack("video", 1))
    """)
    assert count == "3", count


def layout() -> dict[str, str]:
    """Each track's clips as start-end, in frames from the start of the timeline.

    For example {"V1": "0-144 144-288", "A1": "0-144"}. A locked track's name ends in "x".
    """
    text = run("""
        local timeline, parts = project:GetCurrentTimeline(), {}
        local zero = timeline:GetStartFrame()
        for _, kind in ipairs({"video", "audio"}) do
            for index = 1, timeline:GetTrackCount(kind) do
                local lock = timeline:GetIsTrackLocked(kind, index) and "x" or ""
                parts[#parts + 1] = "," .. kind:sub(1, 1):upper() .. index .. lock
                for _, clip in ipairs(timeline:GetItemListInTrack(kind, index) or {}) do
                    parts[#parts + 1] = string.format("%d-%d", clip:GetStart() - zero, clip:GetEnd() - zero)
                end
            end
        end
        report(table.concat(parts, " "))
    """)
    tracks = (part.split() for part in text.split(",") if part.strip())
    return {name: " ".join(places) for name, *places in tracks}


def add_overlay_and_music() -> None:
    """Put a picture on V2 and music on A2 that both cross the cuts on track 1."""
    run("""
        local timeline, pool = project:GetCurrentTimeline(), project:GetMediaPool()
        local zero, clip = timeline:GetStartFrame(), timeline:GetItemListInTrack("video", 1)[1]:GetMediaPoolItem()
        timeline:AddTrack("video")
        timeline:AddTrack("audio", "mono")
        local function add(kind, from, length)
            pool:AppendToTimeline({{mediaPoolItem = clip, startFrame = 0, endFrame = length,
                trackIndex = 2, recordFrame = zero + from, mediaType = kind}})
        end
        add(1, 250, 100)
        add(2, 100, 140)
    """)


def undo(times: int) -> None:
    for _ in range(times):
        require_test_project().press("Edit", "Undo")
        time.sleep(0.4)


def same(found, expected) -> None:
    assert found == expected, f"expected {expected}, found {found}"


def refused(action, reason: str) -> None:
    require_test_project()
    try:
        action()
    except ValueError as error:
        assert reason in str(error), error
    else:
        raise AssertionError(f"Expected a refusal: {reason}")


def check_cut() -> None:
    build_timeline()
    before, after = "0-144 144-288 288-432", "0-144 144-240 240-288 288-432"
    same(layout(), {"V1": before, "A1": before})
    require_test_project()
    live.cut(10)
    same(layout(), {"V1": after, "A1": after})
    require_test_project()
    live.cut(2)  # Straight after each other, as when several cuts are asked for at once.
    live.cut(4)
    after = "0-48 48-96 96-144 144-240 240-288 288-432"
    same(layout(), {"V1": after, "A1": after})
    refused(lambda: live.cut(10), "already has a cut")
    refused(lambda: live.cut(60), "has no clip")
    same(layout(), {"V1": after, "A1": after})


def check_cut_to_beat() -> None:
    """From a song with known hits, through suggest_cuts, to cuts on the open timeline."""
    build_timeline()
    add_overlay_and_music()
    others = {"V2": "250-350", "A2": "100-240"}
    song, hits = MEDIA / "beats.wav", [1.0, 2.5, 4.25, 7.0, 9.5]
    clicks = "+".join(f"between(t,{hit},{hit + 0.05})" for hit in hits)
    subprocess.run(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-y", "-f", "lavfi",
         "-i", f"aevalsrc='(random(0)-0.5)*({clicks})':d=11:s=22050", str(song)],
        check=True, stdin=subprocess.DEVNULL,
    )
    # Two seconds into the timeline, so the hits are at 3, 4.5, 6.25, 9 and 11.5 seconds there.
    cuts = [cut["edit_seconds"] for cut in server.suggest_cuts(str(song), 6, fps=FPS)["cuts"]]
    assert len(cuts) == 5, cuts
    require_test_project()
    server.cut_timeline_to_beat(cuts, section_starts_at=2)
    found = layout()
    same({name: found[name] for name in others}, others)
    same(found["A1"], found["V1"])
    edges = sorted({int(edge) for clip in found["V1"].split() for edge in clip.split("-")})
    wanted = sorted([0, 144, 288, 432, *(round((hit + 2) * FPS) for hit in hits)])
    # An analysis step is shorter than a frame, but can fall on either side of one.
    assert len(edges) == len(wanted) and all(abs(a - b) <= 1 for a, b in zip(edges, wanted)), (edges, wanted)
    undo(1)  # Takes back the last layout(), which renamed the timeline.
    undo(9)  # One for each cut, plus two for each of the two other tracks.
    full = {"V1": "0-144 144-288 288-432", "A1": "0-144 144-288 288-432", **others}
    same(layout(), full)

    refused(lambda: live.cut_many([1, 60]), "no clip at one or more")
    refused(lambda: live.cut_many([6, 12]), "a cut at each of those")
    same(layout(), full)
    require_test_project()
    live.cut_many([12, 3, 3, 6, 1])  # Out of order, one twice, and two that are already cuts.
    after = {"V1": "0-24 24-72 72-144 144-288 288-432", "A1": "0-24 24-72 72-144 144-288 288-432", **others}
    same(layout(), after)

    # The first clip's sound on its own track, running on under the clip that starts at 6 seconds.
    run("""
        local timeline = project:GetCurrentTimeline()
        local first = timeline:GetItemListInTrack("video", 1)[1]
        timeline:DeleteClips({timeline:GetItemListInTrack("audio", 1)[1]}, false)
        timeline:AddTrack("audio", "mono")
        project:GetMediaPool():AppendToTimeline({{mediaPoolItem = first:GetMediaPoolItem(), startFrame = 0,
            endFrame = 140, trackIndex = 3, recordFrame = timeline:GetStartFrame() + 10, mediaType = 2}})
        timeline:SetClipsLinked({first, timeline:GetItemListInTrack("audio", 3)[1]}, true)
    """)
    uneven = {**after, "A1": "24-72 72-144 144-288 288-432", "A3": "10-150"}
    same(layout(), uneven)
    refused(lambda: live.cut_many([0.5, 6.1]), "one at a time")
    same(layout(), uneven)
    run('project:GetCurrentTimeline():SetTrackLock("audio", 1, true)')
    refused(lambda: live.cut_many([2, 8]), "is locked")


def check_delete() -> None:
    build_timeline()
    add_overlay_and_music()
    others = {"V2": "250-350", "A2": "100-240"}
    full = "0-144 144-288 288-432"
    before = {"V1": full, "A1": full, **others}
    same(layout(), before)

    require_test_project()
    server.delete_clip(7, close_gap=False)  # The tool itself, as Claude calls it.
    same(layout(), {"V1": "0-144 288-432", "A1": "0-144 288-432", **others})
    refused(lambda: live.delete(7), "has no clip")
    undo(1)  # Takes back the last layout(), which renamed the timeline.
    undo(1)
    same(layout(), before)

    require_test_project()
    live.delete(7)
    undo(5)  # One, plus two for each of the two other tracks, as delete_clip promises.
    same(layout(), before)
    require_test_project()
    live.delete(6)  # The first frame of the second clip.
    closed = {"V1": "0-144 144-288", "A1": "0-144 144-288", **others}
    same(layout(), closed)

    # Sound that runs past its picture: closing the gap would eat into other clips.
    run("""
        local timeline = project:GetCurrentTimeline()
        local sound = timeline:GetItemListInTrack("audio", 1)
        local first = timeline:GetItemListInTrack("video", 1)[1]
        timeline:DeleteClips({sound[1], sound[2]}, false)
        project:GetMediaPool():AppendToTimeline({{mediaPoolItem = first:GetMediaPoolItem(), startFrame = 0,
            endFrame = 144, trackIndex = 1, recordFrame = timeline:GetStartFrame() + 20, mediaType = 2}})
        timeline:SetClipsLinked({first, timeline:GetItemListInTrack("audio", 1)[1]}, true)
    """)
    refused(lambda: live.delete(3), "if the gap is left open")
    same(layout(), {**closed, "A1": "20-164"})

    run('project:GetCurrentTimeline():SetTrackLock("audio", 1, true)')
    refused(lambda: live.delete(3, close_gap=False), "is locked")
    same(layout(), {"V1": "0-144 144-288", "A1x": "20-164", **others})


def check_delete_stretch() -> None:
    build_timeline()
    add_overlay_and_music()
    others = {"V2": "250-350", "A2": "100-240"}

    def now(track: str) -> None:
        same(layout(), {"V1": track, "A1": track, **others})
        require_test_project()

    require_test_project()
    live.cut(5)
    live.cut(10)
    before = "0-120 120-144 144-240 240-288 288-432"
    now(before)
    refused(lambda: live.delete(5, until=9), "both of its ends")
    refused(lambda: live.delete(4, until=10), "both of its ends")
    now(before)
    server.delete_clip(5, until_seconds=10)  # Two clips, because there was already a cut at 6 seconds.
    now("0-120 120-168 168-312")
    undo(1)  # Takes back the last layout(), which renamed the timeline.
    undo(5)  # Still one step, plus two for each of the two other tracks.
    now(before)
    live.delete(5, until=10, close_gap=False)
    now("0-120 240-288 288-432")
    refused(lambda: live.delete(0, until=12), "empty space in that stretch")
    now("0-120 240-288 288-432")
    live.delete(0, until=12, close_gap=False)
    now("288-432")


def check_delete_between_beats() -> None:
    """At 29.97 frames per second, timecode runs behind real time, which music follows. Both must find their cuts."""
    video = MEDIA / "long clip 29.97.mp4"
    if not video.exists():
        subprocess.run(
            [imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=30000/1001:duration=200",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=200", "-pix_fmt", "yuv420p", str(video)],
            check=True, stdin=subprocess.DEVNULL,
        )
    # A script cannot give a timeline another rate than its project's, but an imported file brings its own.
    empty = MEDIA / "empty 29.97.fcpxml"
    empty.write_text("""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE fcpxml>
<fcpxml version="1.10"><resources><format id="r0" frameDuration="1001/30000s" width="1920" height="1080"/></resources>
<library><event name="empty"><project name="empty"><sequence format="r0" duration="1001/30000s" tcStart="0s" tcFormat="NDF">
<spine><gap name="Gap" offset="0s" start="0s" duration="1001/30000s"/></spine></sequence></project></event></library></fcpxml>
""", encoding="utf-8")
    build_timeline()  # Without a timeline, run() cannot report.

    def start_again() -> None:
        same(run(f"""
            local pool = project:GetMediaPool()
            local clip = pool:ImportMedia({{"{video.as_posix()}"}})[1]
            local timeline = pool:ImportTimelineFromFile("{empty.as_posix()}", {{timelineName = "{time.monotonic_ns()}"}})
            project:SetCurrentTimeline(timeline)
            pool:AppendToTimeline({{{{mediaPoolItem = clip, startFrame = 0, endFrame = 5400, trackIndex = 1,
                recordFrame = timeline:GetStartFrame()}}}})
            resolve:OpenPage("edit")
            report(timeline:GetSettings().timelineFrameRate)
        """, 20), "29.97")
        require_test_project()

    def now(track: str) -> None:
        same(layout(), {"V1": track, "A1": track})
        require_test_project()

    start_again()
    server.cut_timeline_to_beat([30, 60, 120.5])
    now("0-899 899-1798 1798-3611 3611-5400")
    server.delete_clip(60, until_seconds=120.5, close_gap=False)
    now("0-899 899-1798 3611-5400")
    refused(lambda: live.delete(31, until=60), "both of its ends")
    now("0-899 899-1798 3611-5400")
    server.delete_clip(30, until_seconds=60)
    now("0-899 2712-4501")

    start_again()
    live.cut(60)  # By timecode, as Resolve shows it above the viewer.
    live.cut(120)
    server.delete_clip(60, until_seconds=120)
    now("0-1800 1800-3600")
    server.cut_timeline_to_beat([90])
    server.delete_clip(60, until_seconds=90)  # One end of each kind.
    now("0-1800 1800-2703")


def check_trim() -> None:
    build_timeline()
    add_overlay_and_music()
    others = {"V2": "250-350", "A2": "100-240"}
    full = "0-144 144-288 288-432"

    def now(track: str) -> None:
        same(layout(), {"V1": track, "A1": track, **others})
        require_test_project()

    now(full)
    server.trim_clip(7, "end", remove_seconds=2)
    now("0-144 144-240 240-384")
    undo(1)  # Takes back the last layout(), which renamed the timeline.
    undo(6)  # Two, plus two for each of the two other tracks, as trim_clip promises.
    now(full)
    server.trim_clip(7, "end", remove_seconds=2, close_gap=False)
    now("0-144 144-240 288-432")
    server.trim_clip(2, "start", close_gap=False)  # The first clip now starts at 2 seconds.
    now("48-144 144-240 288-432")
    server.trim_clip(13, "start", remove_seconds=1)
    now("48-144 144-240 288-408")
    # The third clip must have lost its first second, not its last.
    left = run("""
        local parts = {}
        for _, kind in ipairs({"video", "audio"}) do
            for _, clip in ipairs(project:GetCurrentTimeline():GetItemListInTrack(kind, 1)) do
                parts[#parts + 1] = clip:GetLeftOffset()
            end
        end
        report(table.concat(parts, " "))
    """)
    same(left, "48 0 24 48 0 24")
    server.trim_clip(5, "end")  # The first clip now ends at 5 seconds.
    now("48-120 120-216 264-384")

    refused(lambda: live.trim(3, "end", 3), "all of the clip")
    refused(lambda: live.trim(2, "start"), "none of it")
    refused(lambda: live.trim(10, "end", 1), "has no clip")
    now("48-120 120-216 264-384")

    # Sound that starts before its picture: one cut cannot take the same piece off both.
    run("""
        local timeline = project:GetCurrentTimeline()
        local sound = timeline:GetItemListInTrack("audio", 1)
        local first = timeline:GetItemListInTrack("video", 1)[1]
        timeline:DeleteClips({sound[1]}, false)
        project:GetMediaPool():AppendToTimeline({{mediaPoolItem = first:GetMediaPoolItem(), startFrame = 0,
            endFrame = 90, trackIndex = 1, recordFrame = timeline:GetStartFrame() + 30, mediaType = 2}})
        timeline:SetClipsLinked({first, timeline:GetItemListInTrack("audio", 1)[1]}, true)
    """)
    uneven = {"V1": "48-120 120-216 264-384", "A1": "30-120 120-216 264-384", **others}
    same(layout(), uneven)
    refused(lambda: live.trim(3, "start", 0.5), "does not start or end together")
    same(layout(), uneven)
    run('project:GetCurrentTimeline():SetTrackLock("audio", 1, true)')
    refused(lambda: live.trim(6, "end", 1), "is locked")


def check_zoom() -> None:
    build_timeline()
    add_overlay_and_music()
    full = "0-144 144-288 288-432"
    places = {"V1": full, "A1": full, "V2": "250-350", "A2": "100-240"}

    def looks() -> str:
        """Zoom, or zoom and position, of every picture on the first two video tracks."""
        text = run("""
            local parts = {}
            for track = 1, 2 do
                for _, clip in ipairs(project:GetCurrentTimeline():GetItemListInTrack("video", track) or {}) do
                    local x, y = clip:GetProperty("ZoomX"), clip:GetProperty("ZoomY")
                    local pan, tilt = clip:GetProperty("Pan"), clip:GetProperty("Tilt")
                    local place = (pan ~= 0 or tilt ~= 0) and string.format(" at %.0f %.0f", pan, tilt) or ""
                    parts[#parts + 1] = string.format("%.2f", x) .. (x ~= y and string.format(" by %.2f", y) or "") .. place
                end
            end
            report(table.concat(parts, ", "))
        """)
        require_test_project()
        return text

    same(looks(), "1.00, 1.00, 1.00, 1.00")
    refused(lambda: live.zoom(None, 7), "nothing to set back")
    server.zoom_clip(1.5, seconds=7)
    same(looks(), "1.00, 1.50, 1.00, 1.00")
    undo(1)  # Takes back the last looks(), which renamed the timeline.
    undo(1)  # As zoom_clip promises.
    same(looks(), "1.00, 1.00, 1.00, 1.00")
    refused(lambda: live.zoom(None, 7), "nothing to set back")
    server.zoom_clip(1.5, clip="middle")
    server.zoom_clip(1.2, seconds=7)  # Closer still, from how it looks now.
    server.zoom_clip(2, clip=1, video_track=2)
    same(looks(), "1.00, 1.80, 1.00, 2.00")
    same(layout(), places)
    require_test_project()

    # A zoomed clip that is cut must go back as two pieces, the second with a new id.
    live.cut(8)
    server.zoom_clip(seconds=9, set_back=True)
    same(looks(), "1.00, 1.80, 1.00, 1.00, 2.00")
    server.zoom_clip(seconds=7, set_back=True)
    same(looks(), "1.00, 1.00, 1.00, 1.00, 2.00")
    refused(lambda: live.zoom(None, 7), "nothing to set back")

    # A clip that was already zoomed and moved by hand grows around the middle of the frame, and goes back to that.
    run("""
        local clip = project:GetCurrentTimeline():GetItemListInTrack("video", 1)[1]
        clip:SetProperty("ZoomX", 2) clip:SetProperty("Pan", 100) clip:SetProperty("Tilt", -40)
    """)
    server.zoom_clip(1.5, clip=1)
    grown, by_hand = ("%s, 1.00, 1.00, 1.00, 2.00" % first for first in ("3.00 at 150 -60", "2.00 at 100 -40"))
    same(looks(), grown)
    undo(1)  # The last looks().
    undo(3)  # Zoom, and each direction it had been moved.
    same(looks(), by_hand)
    server.zoom_clip(1.5, clip=1)
    same(looks(), grown)
    server.zoom_clip(clip=1, set_back=True)
    same(looks(), by_hand)

    refused(lambda: live.zoom(2, 60), "has no clip")
    for _ in range(2):
        live.zoom(7, clip=-1)
    refused(lambda: live.zoom(7, clip=-1), "closer than")
    same(looks(), "2.00 at 100 -40, 1.00, 1.00, 49.00, 2.00")
    run('project:GetCurrentTimeline():SetTrackLock("video", 1, true)')
    refused(lambda: live.zoom(2, 1), "is locked")

    video = str(MEDIA / "test clip 1.mp4")
    require_test_project()
    build.build(
        f"zooms {time.monotonic_ns()}",
        [{"path": video, "start_frame": 0, "frames": 48, "move": {"zoom": 2}}],
        [{"text": "TITLE", "start_frame": 48, "frames": 24, "font": "Arial", "style": "Bold", "size": 0.1}], fps=FPS,
    )
    refused(lambda: live.zoom(1.2, 1), "moves while")
    refused(lambda: live.zoom(1.2, 2.5), "a title")


def check_titles() -> None:
    # Wide, because more lines of text run off a wide frame first. The check before this may have made it tall.
    run("""
        project:SetSetting("timelineResolutionWidth", "1920")
        project:SetSetting("timelineResolutionHeight", "1080")
    """)
    build_timeline()
    add_overlay_and_music()
    full = "0-144 144-288 288-432"
    places = {"V1": full, "A1": full, "V2": "250-350", "A2": "100-240"}

    def now(**titles: str) -> None:
        same(layout(), {**places, **titles})
        require_test_project()

    def texts(track: int) -> str:
        found = run(f"""
            local parts = {{}}
            for _, clip in ipairs(project:GetCurrentTimeline():GetItemListInTrack("video", {track})) do
                local comp = clip:GetFusionCompByIndex(1)
                local tool = comp and comp:FindTool("Template")
                if tool then
                    parts[#parts + 1] = string.format("%s %.2f %.2f %.1f", tool.StyledText[0], tool.Size[0], tool.Center[0][2], tool.Blue1[0])
                end
            end
            report(table.concat(parts, ", "))
        """)
        require_test_project()
        return found

    def add(*titles: tuple, **look) -> int:
        keys = ("text", "seconds", "length")
        return server.add_titles([server.TimedTitle(**dict(zip(keys, title))) for title in titles], **look)["video_track"]

    now()
    # Over the clip on V1 only, so V2 is free there. Longer than the 5 seconds Resolve gives a title.
    same(add(("HELLO", 1, 7)), 2)
    now(V2="24-192 250-350")
    same(texts(2), "HELLO 0.10 0.50 1.0")
    undo(2)  # The last layout() and texts(), which renamed the timeline.
    undo(2)  # Two for each title that stays a second or longer.
    now()

    # Word by word on known beats, over the overlay too, so on a new track. Two are shorter than a second.
    def beat_words() -> None:
        same(add(("GO", 0.5), ("NOW", 1.25, 2), ("FAST", 9, 0.25), section_starts_at=2, size=0.3, position="bottom", color="#FFCC00"), 3)
        now(V3="60-78 78-126 264-270")

    beat_words()
    undo(1)  # The last layout().
    undo(9)  # Three for each of the two short titles, two for the other, and one for the new track.
    now()
    beat_words()
    same(texts(3), "GO 0.30 0.20 0.0, NOW 0.30 0.20 0.0, FAST 0.30 0.20 0.0")

    # The user's own range and locks must stay, and neither may move a title. The next one goes above the others.
    run("""
        local timeline = project:GetCurrentTimeline()
        timeline:SetMarkInOut(10, 40)
        timeline:SetTrackLock("video", 1, true)
        timeline:SetTrackLock("video", 2, true)
    """)
    require_test_project()
    same(add(("OVER\nIT", 3), position="top"), 4)
    same(texts(4), "OVER_IT 0.10 0.73 1.0")  # A second line goes below the first, not off the frame.
    same(add(("END", 17)), 3)  # Two seconds would run past the end, so it stops there.
    locked = {"V1x": full, "A1": full, "V2x": "250-350", "A2": "100-240", "V3": "60-78 78-126 264-270 408-432", "V4": "72-120"}
    same(layout(), locked)
    same(run("""
        local range = project:GetCurrentTimeline():GetMarkInOut().video
        report(range["in"] .. " " .. range["out"])
    """), "10 40")
    refused(lambda: live.titles([("A", 1, 1), ("LATE", 18, 1)]), "ends before")
    refused(lambda: live.titles([("A", 1, 0.01)]), "less than one frame")
    same(layout(), locked)
    run('project:GetCurrentTimeline():SetTrackLock("video", 2, false)')
    require_test_project()
    live.delete(3.5, 3, close_gap=False)  # As add_titles says to take one out.
    same(layout(), {**{name: at for name, at in locked.items() if name != "V2x"}, "V2": "250-350", "V3": "60-78 264-270 408-432"})


def check_undo() -> None:
    """Every kind of edit, taken back whole, also several in a row. layout() renames the timeline, so it comes last."""
    build_timeline()
    add_overlay_and_music()
    full = "0-144 144-288 288-432"
    before = {"V1": full, "A1": full, "V2": "250-350", "A2": "100-240"}

    def title(*seconds: float) -> None:
        server.add_titles([server.TimedTitle(text="HI", seconds=second, length=0.5) for second in seconds])

    def zooms() -> str:
        return run("""
            local clip = project:GetCurrentTimeline():GetItemListInTrack("video", 1)[2]
            report(string.format("%.2f %.0f %.0f", clip:GetProperty("ZoomX"), clip:GetProperty("Pan"), clip:GetProperty("Tilt")))
        """)

    # Already zoomed and moved by hand, so that a zoom takes three steps.
    run("""
        local clip = project:GetCurrentTimeline():GetItemListInTrack("video", 1)[2]
        clip:SetProperty("ZoomX", 2) clip:SetProperty("Pan", 100) clip:SetProperty("Tilt", -40)
    """)
    live.done_edits.clear()
    refused(live.undo, "no edit to undo")
    edits = {
        "cut": lambda: server.cut_timeline(10), "cuts": lambda: server.cut_timeline_to_beat([1, 3, 9]),
        "delete": lambda: server.delete_clip(7), "trim end": lambda: server.trim_clip(7, "end", 2),
        "zoom": lambda: server.zoom_clip(1.5, seconds=7), "titles": lambda: title(1, 11),
    }
    for name, make in edits.items():
        require_test_project()
        make()
        same(server.undo_edit()["undone"], name)
        same(layout(), before)
        same(zooms(), "2.00 100 -40")

    # With no other tracks nothing is locked, so the last step to undo is a cut or a title itself. The step
    # before the edit, which is a track that is still there, must not go too.
    build_timeline()
    run('project:GetCurrentTimeline():AddTrack("video")')
    alone = {"V1": full, "A1": full, "V2": ""}
    require_test_project()
    for make in (lambda: server.cut_timeline_to_beat([1, 3]), lambda: server.cut_timeline_to_beat([1, 3, 9]), lambda: title(1), lambda: title(1, 3)):
        run('local t = project:GetCurrentTimeline() t:DeleteTrack("video", 2) t:AddTrack("video")')
        require_test_project()
        make()
        server.undo_edit()
        same(layout(), alone)

    build_timeline()
    add_overlay_and_music()
    run("""
        local clip = project:GetCurrentTimeline():GetItemListInTrack("video", 1)[2]
        clip:SetProperty("ZoomX", 2) clip:SetProperty("Pan", 100) clip:SetProperty("Tilt", -40)
    """)

    # Several in a row, and a new one after an undo.
    require_test_project()
    for name in ("cut", "delete", "zoom"):
        edits[name]()
    same([server.undo_edit()["undone"], server.undo_edit()["undone"]], ["zoom", "delete"])
    edits["trim end"]()
    same([server.undo_edit()["undone"], server.undo_edit()["undone"]], ["trim end", "cut"])
    refused(live.undo, "no edit to undo")
    same(layout(), before)
    same(zooms(), "2.00 100 -40")

    # Something else was done since: here layout() renamed the timeline. Nothing may be lost.
    require_test_project()
    live.cut(10)
    after = {**before, "V1": "0-144 144-240 240-288 288-432", "A1": "0-144 144-240 240-288 288-432"}
    same(layout(), after)
    refused(live.undo, "changed in another way")
    same(layout(), after)

    # Tracks the user had locked stay locked.
    run('project:GetCurrentTimeline():SetTrackLock("video", 2, true)')
    require_test_project()
    title(1)
    live.cut(1)
    live.undo()
    live.undo()
    same(layout(), {"V1": after["V1"], "V2x": "250-350", "A1": after["A1"], "A2": "100-240"})


def check_undo_many() -> None:
    """More steps than Edit > History lists, so their number is not known. The cut before them must stay."""
    build_timeline()
    require_test_project()
    live.cut(17)
    live.cut_many([number / 2 for number in range(1, 24) if number != 12])
    assert live.done_edits[-1][3] is None, live.done_edits[-1]
    same(server.undo_edit()["undone"], "cuts")
    track = "0-144 144-288 288-408 408-432"
    same(layout(), {"V1": track, "A1": track})


def check_title_letters() -> None:
    """Letters other than plain English ones must reach the title as they are, such as the ’ that Claude often writes."""
    build_timeline()
    words = ["DON’T", "CAFÉ", 'say "hi" \\ 100%']
    require_test_project()
    server.add_titles([server.TimedTitle(text=word, seconds=2 * index, length=1) for index, word in enumerate(words)])
    # run() only passes on plain letters, so this sends the number of each byte.
    found = run("""
        local parts = {}
        for _, clip in ipairs(project:GetCurrentTimeline():GetItemListInTrack("video", 2)) do
            local text = clip:GetFusionCompByIndex(1):FindTool("Template").StyledText[0]
            parts[#parts + 1] = text:gsub(".", function(letter) return string.format("%02x", letter:byte()) end)
        end
        report(table.concat(parts, " "))
    """)
    same([bytes.fromhex(word).decode() for word in found.split()], words)


def check_title_width() -> None:
    """A word too long for its size must still fit in the frame, as seen in exported frames. Short words keep their size."""
    words = ["GO", "UNSTOPPABLE", "WWWW WWWW WWWW"]
    build_timeline()  # Without a timeline, run() cannot report.
    for width, height in ((1080, 1920), (1920, 1080)):  # Wide last, as the other checks expect.
        run(f"""
            project:SetSetting("timelineResolutionWidth", "{width}")
            project:SetSetting("timelineResolutionHeight", "{height}")
        """)
        build_timeline()
        require_test_project()
        server.add_titles([server.TimedTitle(text=word, seconds=2 * index, length=1) for index, word in enumerate(words)], size=0.3)
        frames = [MEDIA / f"title {time.monotonic_ns()} {index}.png" for index in range(len(words))]
        try:
            # Without the picture, so that only the letters are bright.
            sizes = run(f"""
                local timeline, sizes = project:GetCurrentTimeline(), {{}}
                timeline:SetTrackEnable("video", 1, false)
                for index, path in ipairs({{{", ".join(f'"{frame.as_posix()}"' for frame in frames)}}}) do
                    timeline:SetCurrentTimecode(string.format("01:00:%02d:12", 2 * index - 2))
                    bmd.wait(0.5)
                    project:ExportCurrentFrameAsStill(path)
                    local clip = timeline:GetItemListInTrack("video", 2)[index]
                    sizes[index] = string.format("%.3f", clip:GetFusionCompByIndex(1):FindTool("Template").Size[0])
                end
                report(table.concat(sizes, " "))
            """, 30).split()
            sides = []
            for frame in frames:
                wait(frame.exists, 10, "the exported frame")
                pixels = subprocess.run(
                    [imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-i", str(frame), "-vf", "format=gray", "-f", "rawvideo", "-"],
                    stdin=subprocess.DEVNULL, capture_output=True, check=True,
                ).stdout
                bright = np.flatnonzero((np.frombuffer(pixels, np.uint8).reshape(height, width) > 128).any(axis=0))
                sides.append((round(int(bright[0]) / width, 3), round(1 - (int(bright[-1]) + 1) / width, 3)))
        finally:
            for frame in frames:
                frame.unlink(missing_ok=True)
        print(f"  {width}x{height}: sizes {sizes}, empty at the left and right {sides}", flush=True)
        assert all(0.02 < side for both in sides for side in both), f"a title runs off the frame: {sides}"
        same(sizes[0], "0.300")


def check_big_timeline() -> None:
    """An edit and its undo must finish, and soon, with hundreds of clips on eight tracks."""
    build_timeline()
    run("""
        local timeline, pool = project:GetCurrentTimeline(), project:GetMediaPool()
        local zero, source = timeline:GetStartFrame(), timeline:GetItemListInTrack("video", 1)[1]:GetMediaPoolItem()
        for _ = 1, 3 do timeline:AddTrack("video") timeline:AddTrack("audio", "mono") end
        local new = {}
        local function add(track, frame, kind)
            new[#new + 1] = {mediaPoolItem = source, startFrame = 10, endFrame = 34, trackIndex = track,
                recordFrame = zero + frame, mediaType = kind}
        end
        for index = 0, 199 do add(1, 432 + index * 24) end
        for track = 2, 4 do
            for index = 0, 40 do add(track, index * 48, 1) add(track, index * 48, 2) end
        end
        pool:AppendToTimeline(new)
    """, 90)

    def summary() -> str:
        """How many clips each track has, where they all are together, and whether it is locked."""
        return run("""
            local timeline, parts = project:GetCurrentTimeline(), {}
            for _, kind in ipairs({"video", "audio"}) do
                for index = 1, timeline:GetTrackCount(kind) do
                    local clips, sum = timeline:GetItemListInTrack(kind, index), 0
                    for _, clip in ipairs(clips) do sum = sum + clip:GetStart() - timeline:GetStartFrame() end
                    parts[#parts + 1] = #clips .. " " .. sum .. (timeline:GetIsTrackLocked(kind, index) and "x" or "")
                end
            end
            report(table.concat(parts, ", "))
        """, 30)

    before = summary()
    for name, make in {  # Other edits undo in the same ways, and check_undo covers them.
        "cut": lambda: server.cut_timeline(10), "trim end": lambda: server.trim_clip(7, "end", 1),
        "titles": lambda: server.add_titles([server.TimedTitle(text="HI", seconds=at, length=0.5) for at in (1, 2)]),
    }.items():
        require_test_project()
        make()
        started = time.monotonic()
        same(server.undo_edit()["undone"], name)
        took = time.monotonic() - started
        assert took < 35, f"undoing {name} took {took:.0f} seconds"  # A cut once took 56, and a trim gave up partway.
        same(summary(), before)


def check_delete_by_place() -> None:
    build_timeline()
    add_overlay_and_music()
    others = {"V2": "250-350", "A2": "100-240"}

    def now(track: str) -> None:
        same(layout(), {"V1": track, "A1": track, **others})
        require_test_project()

    require_test_project()
    live.cut(2)
    now("0-48 48-144 144-288 288-432")
    refused(lambda: live.delete(clip="middle"), "earlier or the later")  # Two of the four share the middle.
    refused(lambda: live.delete(clip=5), "too few clips")
    refused(lambda: live.delete(clip=-5), "too few clips")
    now("0-48 48-144 144-288 288-432")
    server.delete_clip(clip="later middle")
    now("0-48 48-144 144-288")
    server.delete_clip(clip="middle", close_gap=False)
    now("0-48 144-288")
    live.delete(clip=-1)
    now("0-48")
    refused(lambda: live.delete(clip="middle"), "too few clips")
    live.cut(1)
    live.delete(clip=1)
    now("0-24")


def check_local_model() -> None:
    """Plain requests, through the small model and the MCP server, to the timeline. Needs Ollama."""
    others = {"V2": "250-350", "A2": "100-240"}

    async def requests(steps: list[tuple[str, str]]) -> None:
        build_timeline()
        add_overlay_and_music()
        server_file = StdioServerParameters(command=sys.executable, args=[str(local_edit.SERVER)])
        async with Client(server_file) as client:
            talk = local_edit.Talk()
            for request, main_track in steps:
                require_test_project()
                started = time.monotonic()
                try:
                    shown = await local_edit.run_request(client, request, talk)
                except ValueError as error:
                    shown = [str(error)]
                print(f"  {request!r}, {time.monotonic() - started:.1f} s: {'; '.join(shown)}", flush=True)
                same(layout(), {"V1": main_track, "A1": main_track, **others})

    asyncio.run(requests([
        # There is already a cut at 6 seconds, inside the first stretch and at the start of the second.
        ("Cut at 5 and 10 seconds and then delete the one in the middle.", "0-120 120-168 168-312"),
        ("cut at 5 and 8 seconds, then delete the middle piece and leave the gap", "0-120 192-312"),
    ]))
    asyncio.run(requests([
        ("cut at 2 and 4 seconds", "0-48 48-96 96-144 144-288 288-432"),
        ("um can you split it at ten seconds please", "0-48 48-96 96-144 144-240 240-288 288-432"),
        ("remove the clip at 3 seconds but leave the gap", "0-48 96-144 144-240 240-288 288-432"),
        ("delete the clips at 5 and 11 seconds", "0-48 96-192 192-336"),
        ("undo that", "0-48 96-192 192-336"),
        ("get rid of the blurry one", "0-48 96-192 192-336"),  # Asks which one that is.
        ("the last one", "0-48 96-192"),
        ("Cut the clip at 5th and the 7th second and then delete the one that's in the middle.",
         "0-48 96-120 120-144"),
        ("delete the middle clip and leave the gap", "0-48 120-144"),
        ("cut at 1 second", "0-24 24-48 120-144"),
        ("cut half a second after 5 seconds", "0-24 24-48 120-132 132-144"),
        ("delete the middle one, don't close the gap", "0-24 24-48 120-132 132-144"),  # Asks which of two.
        ("the later one", "0-24 24-48 132-144"),
    ]))


def check_build() -> None:
    """Build an edit with every feature in the open project, then in a new one."""
    build_timeline()
    video, name = str(MEDIA / "test clip 1.mp4"), f"built {time.monotonic_ns()}"
    clips = [
        {"path": video, "start_frame": 0, "frames": 20, "track": 2},
        {"path": video, "start_frame": 30, "frames": 60, "from_seconds": 1, "speed": 50, "zoom": 1.5,
         "move": {"zoom": 2, "x": 100}},
        {"path": video, "start_frame": 30, "frames": 60, "track": 2, "speed": 50, "rotate": 20, "crop": {"left": 25, "top": 10},
         "fade_in": 12, "black_and_white": True, "grain": 0.5},
    ]
    titles = [
        {"text": word, "start_frame": start, "frames": 10, "font": "Arial", "style": "Bold", "size": 0.3, "video_inside": True}
        for word, start in (("ONE", 0), ("TWO", 10))
    ]
    expected = {"V1": "0-10 10-20 30-90", "V2": "0-20 30-90", "A1": "0-90"}

    def details() -> str:
        return run("""
            local timeline, parts = project:GetCurrentTimeline(), {}
            for track = 1, 2 do
                for _, clip in ipairs(timeline:GetItemListInTrack("video", track)) do
                    local comp = clip:GetFusionCompByIndex(1)
                    local title = comp and comp:FindTool("Template")
                    local text = title and title.StyledText[0]
                    local look = comp and comp:FindTool("FilmGrain1") and comp:FindTool("BrightnessContrast1") and " look" or ""
                    local mode = clip:GetProperty("CompositeMode")
                    local kind = mode == resolve.COMPOSITE_ALPHA and "shape" or mode == resolve.COMPOSITE_FOREGROUND and "inside"
                    parts[#parts + 1] = (text or "clip") .. " " .. (kind or "normal") .. " "
                        .. string.format("%.0f %.2f", clip:GetSpeed().Percentage, clip:GetProperty("ZoomX")) .. look
                    if clip:GetProperty("RotationAngle") ~= 0 then
                        parts[#parts] = parts[#parts] .. string.format(" %.0f %.0f %.0f", clip:GetProperty("RotationAngle"),
                            clip:GetProperty("CropLeft"), clip:GetProperty("CropTop"))
                    end
                end
            end
            report(table.concat(parts, ", "))
        """)

    found = "ONE shape 100 1.00, TWO shape 100 1.00, clip normal 50 4.74, clip inside 100 3.16, clip normal 50 3.16 look -20 270 61"
    require_test_project()
    build.build(name, clips, titles, video, fps=FPS)
    # This comes before layout(), which renames the timeline.
    refused(lambda: build.build(name, clips, titles, video, fps=FPS), "already has a timeline with that name")
    same(layout(), expected)
    same(details(), found)

    project = f"{PREFIX}build {time.strftime('%H%M%S')}"
    require_test_project()
    # At the same rate as other test projects, because the next check may reuse this one.
    build.build(name, clips, titles, video, new_project=project, fps=FPS)
    same(require_test_project().window.CurrentName.removeprefix(TITLE), project)
    same(layout(), expected)
    same(details(), found)
    refused(lambda: build.build("other", clips, titles, new_project=project, fps=FPS), "a project with that name already exists")


def check_still_picture() -> None:
    """A still image must grow and fade out. Only a render shows whether Resolve kept that."""
    build_timeline()
    picture, name = MEDIA / "white.png", f"still {time.monotonic_ns()}"
    if not picture.exists():
        subprocess.run(
            [imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-f", "lavfi", "-i", "color=white:size=640x360",
             "-frames:v", "1", str(picture)], check=True, stdin=subprocess.DEVNULL,
        )
    require_test_project()
    build.build(name, [{"path": str(picture), "start_frame": 0, "frames": 48, "zoom": 0.5, "move": {"zoom": 1},
                        "fade_out": 12}], [], fps=FPS, size=(1920, 1080))
    movie = MEDIA / f"{name}.mp4"
    run(f"""
        project:SetCurrentRenderFormatAndCodec("mp4", "H264")
        project:SetRenderSettings({{SelectAllFrames = true, TargetDir = "{MEDIA.as_posix()}", CustomName = "{name}",
            ExportVideo = true, ExportAudio = false, FormatWidth = 1920, FormatHeight = 1080}})
        local job = project:AddRenderJob()
        project:StartRendering({{job}}, false)
        while project:IsRenderingInProgress() do bmd.wait(0.3) end
        project:DeleteRenderJob(job)
        resolve:OpenPage("edit")  -- The report is read there.
    """, 60)

    def light() -> bytes:
        """The average brightness of every frame, once the render is finished."""
        return subprocess.run(
            [imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-i", str(movie), "-vf", "scale=1:1:flags=area,format=gray",
             "-f", "rawvideo", "-"], stdin=subprocess.DEVNULL, capture_output=True,
        ).stdout

    try:
        frames = wait(lambda: movie.exists() and len(found := light()) == 48 and found, 10, "the render")
    finally:
        movie.unlink(missing_ok=True)
    # It starts at a quarter of the frame, is still growing at frame 30, and is almost gone at the end.
    assert 45 < frames[0] < 85 and frames[30] > frames[0] + 50 and frames[47] < 45, list(frames)


CHECKS = [check_cut, check_cut_to_beat, check_delete, check_delete_by_place, check_delete_stretch, check_delete_between_beats,
          check_trim, check_zoom, check_titles, check_title_letters, check_title_width, check_undo, check_undo_many, check_big_timeline, check_build,
          check_still_picture]
if "--local" in sys.argv:
    CHECKS = [check_local_model]
if names := [name for name in sys.argv[1:] if not name.startswith("--")]:  # Such as check_undo, while working on one.
    CHECKS = [check for check in CHECKS if check.__name__ in names]


def finish(started: bool) -> None:
    """Delete older test projects, save this one, and close Resolve if this opened it."""
    run(f"""
        local manager = resolve:GetProjectManager()
        for _, name in ipairs(manager:GetProjectListInCurrentFolder()) do
            if name ~= project:GetName() and name:sub(1, {len(PREFIX)}) == "{PREFIX}" then
                manager:DeleteProject(name)
            end
        end
    """)
    if started:
        require_test_project().press("File", "Save Project")
        time.sleep(2)
        require_test_project().press("DaVinci Resolve", "Quit DaVinci Resolve")


def main() -> int:
    try:
        started = open_test_project()
        for check in CHECKS:
            check()
            print(f"{check.__name__}: passed in the real Resolve")
        finish(started)
    except UserIsWorking as reason:
        print(f"SKIPPED: {reason}")
        return 3
    print("All live checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
