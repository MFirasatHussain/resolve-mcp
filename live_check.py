"""Test live edits in the real DaVinci Resolve, inside a throwaway project.

Run with: D:/resolve-mcp/.venv/Scripts/python.exe live_check.py

It never edits the user's work. If one of their projects is open it stops
with exit code 3 and changes nothing. Otherwise it makes a project named
"resolve-mcp test ...", fills it with generated clips, makes real edits there
and compares the timeline with what it should be.

Scripts in free Resolve cannot write files, so a script reports back by
renaming the test timeline, whose name can be read above the viewer.
"""

import subprocess
import sys
import tempfile
import time
from pathlib import Path

import imageio_ffmpeg

import live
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


def control(parent, id_ending: str):
    items = parent.FindAll(uia.TreeScope_Descendants, api.CreateTrueCondition())
    for index in range(items.Length):
        if items.GetElement(index).CurrentAutomationId.endswith(id_ending):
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
    title = control(main, "cbboxTitle") if main else None
    return title.CurrentName if title else ""


def run(lua: str) -> str:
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
        wait(lambda: timeline_name().startswith(token), 8, "the script to report")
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


def clips(kind: str = "video", track: int = 1) -> list[tuple[int, int]]:
    """Each clip's start and end, in frames from the start of the timeline."""
    text = run(f"""
        local timeline, parts = project:GetCurrentTimeline(), {{}}
        local zero = timeline:GetStartFrame()
        for _, clip in ipairs(timeline:GetItemListInTrack("{kind}", {track}) or {{}}) do
            parts[#parts + 1] = string.format("%d-%d", clip:GetStart() - zero, clip:GetEnd() - zero)
        end
        report(table.concat(parts, ","))
    """)
    return [tuple(int(frame) for frame in part.split("-")) for part in text.split(",") if part]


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
    before = [(0, 144), (144, 288), (288, 432)]
    after = [(0, 144), (144, 240), (240, 288), (288, 432)]
    assert clips() == before, clips()
    require_test_project()
    live.cut(10)
    assert clips() == after, clips()
    assert clips("audio") == after, clips("audio")
    refused(lambda: live.cut(10), "already has a cut")
    refused(lambda: live.cut(60), "has no clip")
    assert clips() == after, clips()


CHECKS = [check_cut]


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
